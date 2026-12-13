// Part III v3 - ASYNCHRONOUS 5x5 box blur: the image is split into 4 horizontal bands,
// each band gets its own CUDA stream doing  H2D copy -> kernel -> D2H copy.
// With pinned host memory the copy engines and the SMs work in parallel, so band b+1's
// upload overlaps band b's kernel (and band b-1's download).
// A band needs 2 extra input rows above/below (halo); neighbouring streams may upload
// those same rows - identical bytes, so the overlap is harmless.
// Prints: kernel_ms (compute only, sum of the 4 band kernels), async_ms (whole
// H2D+kernel+D2H with streams), sync_ms (same work, one stream, no overlap) and a
// per-band timeline of the last repetition.
// Usage: ./async image.raw out.raw [size=4096] [reps=20]
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cuda_runtime.h>

#define CK(x) do { cudaError_t e = (x); if (e != cudaSuccess) { \
    fprintf(stderr, "%s:%d %s\n", __FILE__, __LINE__, cudaGetErrorString(e)); exit(1); } } while (0)
#define R 2
#define TW 32
#define TH 32
#define BY 8
#define SW (TW + 2 * R)
#define SH (TH + 2 * R)
#define NB 4  // bands / streams

// same shared-memory kernel as optimized.cu
__global__ void blur_shared(const unsigned char* __restrict__ in, unsigned char* __restrict__ out,
                            int w, int h, int y0, int y1) {
    __shared__ unsigned char tile[SH][SW];
    int bx = blockIdx.x * TW, by = y0 + blockIdx.y * TH;
    int tid = threadIdx.y * TW + threadIdx.x;
    for (int i = tid; i < SH * SW; i += TW * BY) {
        int ty = i / SW, tx = i % SW;
        int gy = min(max(by + ty - R, 0), h - 1), gx = min(max(bx + tx - R, 0), w - 1);
        tile[ty][tx] = in[gy * w + gx];
    }
    __syncthreads();
    int x = bx + threadIdx.x;
    for (int r = 0; r < TH / BY; r++) {
        int ly = threadIdx.y + r * BY, y = by + ly;
        if (x >= w || y >= y1) continue;
        int sum = 0;
#pragma unroll
        for (int dy = 0; dy <= 2 * R; dy++)
#pragma unroll
            for (int dx = 0; dx <= 2 * R; dx++) sum += tile[ly + dy][threadIdx.x + dx];
        out[y * w + x] = (sum + 12) / 25;
    }
}

int main(int argc, char** argv) {
    if (argc < 3) { fprintf(stderr, "usage: %s in.raw out.raw [size] [reps]\n", argv[0]); return 1; }
    int n = argc > 3 ? atoi(argv[3]) : 4096, reps = argc > 4 ? atoi(argv[4]) : 20;
    if (n % (NB * TH)) { fprintf(stderr, "size must be a multiple of %d\n", NB * TH); return 1; }
    size_t bytes = (size_t)n * n;
    int bh = n / NB;

    unsigned char *h_in, *h_out, *d_in, *d_out;
    CK(cudaMallocHost(&h_in, bytes));  // pinned: required for truly async copies
    CK(cudaMallocHost(&h_out, bytes));
    CK(cudaMalloc(&d_in, bytes));
    CK(cudaMalloc(&d_out, bytes));
    FILE* f = fopen(argv[1], "rb");
    if (!f || fread(h_in, 1, bytes, f) != bytes) { fprintf(stderr, "cannot read %s\n", argv[1]); return 1; }
    fclose(f);

    dim3 block(TW, BY);
    cudaEvent_t start, stop, ev[NB][4];
    CK(cudaEventCreate(&start)); CK(cudaEventCreate(&stop));
    for (int b = 0; b < NB; b++) for (int k = 0; k < 4; k++) CK(cudaEventCreate(&ev[b][k]));
    cudaStream_t s[NB];
    for (int b = 0; b < NB; b++) CK(cudaStreamCreate(&s[b]));

    // --- baseline: one stream, upload all -> blur all -> download all (no overlap) ---
    double sync_ms = 0;
    for (int rep = -1; rep < reps; rep++) {  // rep -1 = warm-up
        CK(cudaEventRecord(start));
        CK(cudaMemcpy(d_in, h_in, bytes, cudaMemcpyHostToDevice));
        blur_shared<<<dim3(n / TW, n / TH), block>>>(d_in, d_out, n, n, 0, n);
        CK(cudaMemcpy(h_out, d_out, bytes, cudaMemcpyDeviceToHost));
        CK(cudaEventRecord(stop)); CK(cudaEventSynchronize(stop));
        float ms; CK(cudaEventElapsedTime(&ms, start, stop));
        if (rep >= 0) sync_ms += ms;
    }
    memset(h_out, 0, bytes);

    // --- 4 bands x 4 streams ---
    double async_ms = 0, kernel_ms = 0;
    float tl[NB][4];
    for (int rep = -1; rep < reps; rep++) {
        CK(cudaEventRecord(start));  // legacy default stream: orders before all band streams
        for (int b = 0; b < NB; b++) {
            int y0 = b * bh, y1 = y0 + bh;
            int lo = y0 - R < 0 ? 0 : y0 - R, hi = y1 + R > n ? n : y1 + R;  // rows incl. halo
            CK(cudaEventRecord(ev[b][0], s[b]));
            CK(cudaMemcpyAsync(d_in + (size_t)lo * n, h_in + (size_t)lo * n, (size_t)(hi - lo) * n,
                               cudaMemcpyHostToDevice, s[b]));
            CK(cudaEventRecord(ev[b][1], s[b]));
            blur_shared<<<dim3(n / TW, bh / TH), block, 0, s[b]>>>(d_in, d_out, n, n, y0, y1);
            CK(cudaEventRecord(ev[b][2], s[b]));
            CK(cudaMemcpyAsync(h_out + (size_t)y0 * n, d_out + (size_t)y0 * n, (size_t)bh * n,
                               cudaMemcpyDeviceToHost, s[b]));
            CK(cudaEventRecord(ev[b][3], s[b]));
        }
        CK(cudaEventRecord(stop));  // waits for all band streams
        CK(cudaEventSynchronize(stop));
        CK(cudaGetLastError());
        float ms; CK(cudaEventElapsedTime(&ms, start, stop));
        if (rep < 0) continue;
        async_ms += ms;
        for (int b = 0; b < NB; b++) {
            float k; CK(cudaEventElapsedTime(&k, ev[b][1], ev[b][2]));
            kernel_ms += k;
            for (int j = 0; j < 4; j++) CK(cudaEventElapsedTime(&tl[b][j], start, ev[b][j]));
        }
    }

    f = fopen(argv[2], "wb"); fwrite(h_out, 1, bytes, f); fclose(f);
    printf("kernel_ms=%.4f\nasync_ms=%.4f\nsync_ms=%.4f\n", kernel_ms / reps, async_ms / reps, sync_ms / reps);
    for (int b = 0; b < NB; b++)  // timeline of the last repetition, ms since start
        printf("band=%d h2d=%.4f,%.4f kernel=%.4f,%.4f d2h=%.4f,%.4f\n", b,
               tl[b][0], tl[b][1], tl[b][1], tl[b][2], tl[b][2], tl[b][3]);
    return 0;
}
