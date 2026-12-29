/* gpucheck - quick GPU memory check and stress test (OpenCL).
 *
 *   gpucheck mem    <seconds> <expected_GiB> [options]
 *   gpucheck stress <seconds> <expected_GiB> [options]
 *
 * Every pass writes ALL of the memory first and only then reads ALL of it back.
 * Each 64-bit word holds a value made from its own position and the pass seed, so
 * memory that is missing or mapped twice fails, not only memory with bad bits.
 * Everything is made and checked on the GPU, so a slow PCIe link does not matter.
 *
 * Output: one "key=value ..." line per event. Exit: 0 pass, 1 errors found,
 * 2 could not run (no device, too little memory, driver error).
 *
 * Test-only options: --limit-mib N, --chunk-mib N, --inject-pass N (flip one bit),
 * --alias-pass N (one chunk stands in for another), --any-device
 *
 * USE AT YOUR OWN RISK. No warranty. A pass does not prove that a card is good.
 * See DISCLAIMER.md.   SPDX-License-Identifier: MIT
 */
#define CL_TARGET_OPENCL_VERSION 120
#include <CL/cl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define MAXBUF 512
#define MIB (1024ULL * 1024ULL)

static const char *SRC =
"ulong pat(ulong i, ulong seed, uint mode) {\n"
"  if (mode == 1) return seed;\n"
"  ulong z = i + seed;\n"
"  z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9UL;\n"
"  z = (z ^ (z >> 27)) * 0x94d049bb133111ebUL;\n"
"  z = z ^ (z >> 31);\n"
"  return mode == 2 ? ~z : z;\n"
"}\n"
"__kernel void fill(__global ulong *b, ulong base, ulong seed, uint mode) {\n"
"  size_t i = get_global_id(0);\n"
"  b[i] = pat(base + i, seed, mode);\n"
"}\n"
/* check: count words that differ, remember one position and the differing bits */
"__kernel void check(__global ulong *b, ulong base, ulong seed, uint mode,\n"
"                    __global uint *cnt, __global ulong *info) {\n"
"  size_t i = get_global_id(0);\n"
"  ulong want = pat(base + i, seed, mode);\n"
"  ulong got = b[i];\n"
"  if (got != want) {\n"
"    if (atomic_inc(cnt) == 0) { info[0] = base + i; info[1] = got ^ want; }\n"
"  }\n"
"}\n"
/* flip: check the old value and write its inverse in the same step */
"__kernel void flip(__global ulong *b, ulong base, ulong seed, uint mode,\n"
"                   __global uint *cnt, __global ulong *info) {\n"
"  size_t i = get_global_id(0);\n"
"  ulong want = pat(base + i, seed, mode);\n"
"  ulong got = b[i];\n"
"  if (got != want) {\n"
"    if (atomic_inc(cnt) == 0) { info[0] = base + i; info[1] = got ^ want; }\n"
"  }\n"
"  b[i] = ~want;\n"
"}\n"
/* burn: fixed float + integer work; the same input must always give the same output */
"__kernel void burn(__global uint *out, uint rounds) {\n"
"  uint id = (uint)get_global_id(0);\n"
"  float4 a = (float4)(1.0f + (id & 1023) * 0.0009765625f) + (float4)(0.0f,0.125f,0.25f,0.375f);\n"
"  float4 b = a * 0.5f, c = a * 0.25f, d = a * 0.75f;\n"
"  uint4 h = (uint4)(id, id ^ 0x9e3779b9u, id * 2654435761u, ~id);\n"
"  for (uint r = 0; r < rounds; r++) {\n"
"    a = mad(a, (float4)(0.999f), b * 0.001f); b = mad(b, (float4)(0.998f), c * 0.002f);\n"
"    c = mad(c, (float4)(0.997f), d * 0.003f); d = mad(d, (float4)(0.996f), a * 0.004f);\n"
"    a = mad(a, (float4)(0.999f), c * 0.001f); b = mad(b, (float4)(0.998f), d * 0.002f);\n"
"    c = mad(c, (float4)(0.997f), a * 0.003f); d = mad(d, (float4)(0.996f), b * 0.004f);\n"
"    h = h * 1664525u + 1013904223u; h ^= h >> 13;\n"
"  }\n"
"  uint4 f = as_uint4(a) ^ as_uint4(b) ^ as_uint4(c) ^ as_uint4(d) ^ h;\n"
"  out[id] = f.x ^ (f.y * 3u) ^ (f.z * 5u) ^ (f.w * 7u);\n"
"}\n"
"__kernel void cmp(__global uint *ref, __global uint *out, __global uint *cnt) {\n"
"  size_t i = get_global_id(0);\n"
"  if (ref[i] != out[i]) atomic_inc(cnt);\n"
"}\n";

static double now(void) {
	struct timespec t;
	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec + t.tv_nsec * 1e-9;
}
static void die(const char *what, cl_int e) {
	printf("result=cannot_run reason=\"%s\" code=%d\n", what, e);
	exit(2);
}
#define CK(e, what) do { cl_int _e = (e); if (_e != CL_SUCCESS) die(what, _e); } while (0)

static cl_context ctx;
static cl_command_queue q;
static cl_kernel kfill, kcheck, kflip, kburn, kcmp;
static cl_mem buf[MAXBUF], cntb, infob, ref, out;
static size_t words[MAXBUF];
static cl_ulong base[MAXBUF];
static int nbuf;
static cl_ulong total_words;
static double bytes_moved;
static unsigned long long errors, compute_errors;

/* wait for the kernels just queued, then read the error counter */
static void collect(const char *kind, int pass) {
	cl_uint c = 0, zero = 0;
	cl_ulong info[2] = {0, 0};
	CK(clEnqueueReadBuffer(q, cntb, CL_TRUE, 0, 4, &c, 0, NULL, NULL), "read counter");
	if (!c) return;
	CK(clEnqueueReadBuffer(q, infob, CL_TRUE, 0, 16, info, 0, NULL, NULL), "read info");
	CK(clEnqueueWriteBuffer(q, cntb, CL_TRUE, 0, 4, &zero, 0, NULL, NULL), "reset counter");
	errors += c;
	printf("error kind=%s pass=%d words=%u at_gib=%.3f bits=0x%016llx\n", kind, pass, c,
	       info[0] * 8.0 / (1024.0 * MIB), (unsigned long long)info[1]);
	fflush(stdout);
}
static void run(cl_kernel k, int i, cl_ulong seed, cl_uint mode, int moves) {
	CK(clSetKernelArg(k, 0, sizeof(cl_mem), &buf[i]), "arg");
	CK(clSetKernelArg(k, 1, 8, &base[i]), "arg");
	CK(clSetKernelArg(k, 2, 8, &seed), "arg");
	CK(clSetKernelArg(k, 3, 4, &mode), "arg");
	if (k != kfill) {
		CK(clSetKernelArg(k, 4, sizeof(cl_mem), &cntb), "arg");
		CK(clSetKernelArg(k, 5, sizeof(cl_mem), &infob), "arg");
	}
	CK(clEnqueueNDRangeKernel(q, k, 1, NULL, &words[i], NULL, 0, NULL, NULL), "run kernel");
	bytes_moved += (double)words[i] * 8 * moves;
}
static void flip_bit(void) {	/* test only */
	cl_ulong v;
	int i = nbuf / 2;
	size_t off = (words[i] / 3) * 8;
	CK(clEnqueueReadBuffer(q, buf[i], CL_TRUE, off, 8, &v, 0, NULL, NULL), "inject");
	v ^= 1ULL << 17;
	CK(clEnqueueWriteBuffer(q, buf[i], CL_TRUE, off, 8, &v, 0, NULL, NULL), "inject");
}

static int memory_pass(int pass, double stop, int inject, int alias) {
	static const cl_ulong solid[] = {
		0, 0xffffffffffffffffULL, 0x5555555555555555ULL, 0xaaaaaaaaaaaaaaaaULL,
		0x00ff00ff00ff00ffULL, 0x0f0f0f0f0f0f0f0fULL, 0x3333333333333333ULL };
	int i, special = pass % 4 == 3;
	cl_uint mode = special ? 1 : 0;
	cl_ulong seed = special ? solid[(pass / 4) % 7]
			: (cl_ulong)(pass + 1) * 0x9e3779b97f4a7c15ULL;
	for (i = 0; i < nbuf; i++) run(kfill, i, seed, mode, 1);
	CK(clFinish(q), "fill");
	if (inject == pass) flip_bit();
	if (alias == pass && nbuf > 1)
		CK(clEnqueueCopyBuffer(q, buf[0], buf[1], 0, 0, words[1] * 8, 0, NULL, NULL), "alias");
	for (i = 0; i < nbuf; i++) run(kflip, i, seed, mode, 2);
	collect(special ? "solid" : "address", pass);
	/* the inverse of a hashed value is mode 2; of a solid value, its complement */
	for (i = 0; i < nbuf; i++) run(kcheck, i, special ? ~seed : seed, special ? 1 : 2, 1);
	collect("inverse", pass);
	(void)stop;
	return errors != 0;
}

int main(int ac, char **av) {
	cl_platform_id plat[8];
	cl_device_id dev = NULL;
	cl_uint np = 0, nd, i, cu = 0, zero = 0;
	cl_ulong gmem = 0, maxalloc = 0, want, got = 0, chunk = 1024 * MIB, limit = 0;
	cl_int e;
	char name[256] = "", log[4096] = "";
	int inject = -1, alias = -1, any = 0, a, stress, pass = 0;
	double secs, expect, t0, t1, last;
	cl_program p;

	if (ac < 4) { fprintf(stderr, "usage: gpucheck mem|stress <seconds> <expected GiB>\n"); return 2; }
	stress = !strcmp(av[1], "stress");
	secs = atof(av[2]);
	expect = atof(av[3]);
	for (a = 4; a < ac; a++) {
		if (!strcmp(av[a], "--any-device")) any = 1;
		else if (a + 1 >= ac) die("bad option", 0);
		else if (!strcmp(av[a], "--limit-mib")) limit = strtoull(av[++a], 0, 10) * MIB;
		else if (!strcmp(av[a], "--chunk-mib")) chunk = strtoull(av[++a], 0, 10) * MIB;
		else if (!strcmp(av[a], "--inject-pass")) inject = atoi(av[++a]);
		else if (!strcmp(av[a], "--alias-pass")) alias = atoi(av[++a]);
		else die("bad option", 0);
	}
	setvbuf(stdout, NULL, _IOLBF, 0);

	CK(clGetPlatformIDs(8, plat, &np), "no OpenCL platform (driver not loaded?)");
	for (i = 0; i < np && !dev; i++) {
		if (clGetDeviceIDs(plat[i], any ? CL_DEVICE_TYPE_ALL : CL_DEVICE_TYPE_GPU, 1, &dev, &nd) != CL_SUCCESS)
			dev = NULL;
		else if (!any) {
			cl_uint vid = 0;
			clGetDeviceInfo(dev, CL_DEVICE_VENDOR_ID, sizeof vid, &vid, NULL);
			if (vid != 0x10de) dev = NULL;	/* never the Intel graphics */
		}
	}
	if (!dev) die("no NVIDIA device", 0);
	clGetDeviceInfo(dev, CL_DEVICE_NAME, sizeof name - 1, name, NULL);
	clGetDeviceInfo(dev, CL_DEVICE_GLOBAL_MEM_SIZE, 8, &gmem, NULL);
	clGetDeviceInfo(dev, CL_DEVICE_MAX_MEM_ALLOC_SIZE, 8, &maxalloc, NULL);
	clGetDeviceInfo(dev, CL_DEVICE_MAX_COMPUTE_UNITS, 4, &cu, NULL);
	printf("device name=\"%s\" sm=%u memory_gib=%.2f\n", name, cu, gmem / (1024.0 * MIB));

	ctx = clCreateContext(NULL, 1, &dev, NULL, NULL, &e); CK(e, "create context");
	q = clCreateCommandQueue(ctx, dev, 0, &e); CK(e, "create queue");
	p = clCreateProgramWithSource(ctx, 1, &SRC, NULL, &e); CK(e, "program");
	if (clBuildProgram(p, 1, &dev, "", NULL, NULL) != CL_SUCCESS) {
		clGetProgramBuildInfo(p, dev, CL_PROGRAM_BUILD_LOG, sizeof log - 1, log, NULL);
		fprintf(stderr, "%s\n", log);
		die("GPU program did not build", 0);
	}
	kfill = clCreateKernel(p, "fill", &e); CK(e, "fill");
	kcheck = clCreateKernel(p, "check", &e); CK(e, "check");
	kflip = clCreateKernel(p, "flip", &e); CK(e, "flip");
	kburn = clCreateKernel(p, "burn", &e); CK(e, "burn");
	kcmp = clCreateKernel(p, "cmp", &e); CK(e, "cmp");
	cntb = clCreateBuffer(ctx, CL_MEM_READ_WRITE, 4, NULL, &e); CK(e, "alloc");
	infob = clCreateBuffer(ctx, CL_MEM_READ_WRITE, 16, NULL, &e); CK(e, "alloc");
	CK(clEnqueueWriteBuffer(q, cntb, CL_TRUE, 0, 4, &zero, 0, NULL, NULL), "init");
	size_t nburn = any ? 65536 : 4 * 1024 * 1024;
	cl_uint rounds = any ? 256 : 4096;
	if (stress) {
		ref = clCreateBuffer(ctx, CL_MEM_READ_WRITE, nburn * 4, NULL, &e); CK(e, "alloc");
		out = clCreateBuffer(ctx, CL_MEM_READ_WRITE, nburn * 4, NULL, &e); CK(e, "alloc");
	}

	/* Take as much memory as the card will give, in chunks. OpenCL allocates late,
	 * so touch each chunk to prove it is really there. */
	if (chunk > maxalloc) chunk = maxalloc & ~(MIB - 1);
	want = limit ? limit : gmem;
	while (nbuf < MAXBUF && chunk >= 16 * MIB) {
		cl_ulong n = want - got < chunk ? (want - got) & ~(MIB - 1) : chunk;
		cl_uchar z = 0;
		if (n < 16 * MIB) break;
		buf[nbuf] = clCreateBuffer(ctx, CL_MEM_READ_WRITE, n, NULL, &e);
		if (e == CL_SUCCESS) {
			e = clEnqueueFillBuffer(q, buf[nbuf], &z, 1, 0, n, 0, NULL, NULL);
			if (e == CL_SUCCESS) e = clFinish(q);
			if (e != CL_SUCCESS) clReleaseMemObject(buf[nbuf]);
		}
		if (e != CL_SUCCESS) {
			if (e != CL_MEM_OBJECT_ALLOCATION_FAILURE && e != CL_OUT_OF_RESOURCES
			    && e != CL_OUT_OF_HOST_MEMORY) die("allocate GPU memory", e);
			chunk /= 2;	/* close to full: go on with smaller pieces */
			continue;
		}
		words[nbuf] = n / 8;
		base[nbuf] = total_words;
		total_words += n / 8;
		got += n;
		nbuf++;
	}
	printf("covered gib=%.2f of=%.2f chunks=%d\n", got / (1024.0 * MIB), gmem / (1024.0 * MIB), nbuf);
	if (got / (1024.0 * MIB) < expect * 0.94) die("too little memory could be tested", 0);

	t0 = last = now();
	if (stress) {
		CK(clSetKernelArg(kburn, 0, sizeof(cl_mem), &ref), "arg");
		CK(clSetKernelArg(kburn, 1, 4, &rounds), "arg");
		CK(clEnqueueNDRangeKernel(q, kburn, 1, NULL, &nburn, NULL, 0, NULL, NULL), "burn");
		CK(clFinish(q), "burn");
		CK(clSetKernelArg(kburn, 0, sizeof(cl_mem), &out), "arg");
	}
	do {
		if (stress) {
			double b0 = now();
			do {	/* about 2 s of compute between memory passes */
				cl_uint c = 0;
				CK(clEnqueueNDRangeKernel(q, kburn, 1, NULL, &nburn, NULL, 0, NULL, NULL), "burn");
				CK(clSetKernelArg(kcmp, 0, sizeof(cl_mem), &ref), "arg");
				CK(clSetKernelArg(kcmp, 1, sizeof(cl_mem), &out), "arg");
				CK(clSetKernelArg(kcmp, 2, sizeof(cl_mem), &cntb), "arg");
				CK(clEnqueueNDRangeKernel(q, kcmp, 1, NULL, &nburn, NULL, 0, NULL, NULL), "cmp");
				CK(clEnqueueReadBuffer(q, cntb, CL_TRUE, 0, 4, &c, 0, NULL, NULL), "read");
				if (c) {
					compute_errors += c;
					printf("error kind=compute pass=%d words=%u at_gib=0 bits=0x0\n", pass, c);
					CK(clEnqueueWriteBuffer(q, cntb, CL_TRUE, 0, 4, &zero, 0, NULL, NULL), "reset");
				}
			} while (!compute_errors && now() - b0 < 2.0 && now() - t0 < secs);
		}
		if (!compute_errors) memory_pass(pass, t0 + secs, inject, alias);
		pass++;
		t1 = now();
		if (t1 - last >= 1.0 || errors) {
			printf("progress elapsed=%.1f passes=%d errors=%llu\n", t1 - t0, pass, errors + compute_errors);
			last = t1;
		}
	} while (t1 - t0 < secs && !errors && !compute_errors);

	printf("result=%s passes=%d elapsed=%.1f gbps=%.0f memory_errors=%llu compute_errors=%llu\n",
	       errors || compute_errors ? "errors" : "pass", pass, t1 - t0,
	       bytes_moved / (t1 - t0) / 1e9, errors, compute_errors);
	return errors || compute_errors ? 1 : 0;
}
