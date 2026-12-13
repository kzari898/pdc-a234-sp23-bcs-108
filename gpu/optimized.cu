// Part III v2 - OPTIMIZED 5x5 box blur with SHARED MEMORY tiling.
// A 32x8 thread block computes a 32x32 output tile (4 rows per thread). The block first
// loads the tile plus a 2-pixel halo (36x36 bytes) into shared memory once, with
// consecutive threads reading consecutive bytes of a row (coalesced). The 25 reads per
// pixel then hit shared memory instead of global memory: ~1.27 global loads per output
// pixel instead of 25.
// Usage: ./optimized image.raw out.raw [size=4096] [reps=50]
#include <cstdio>
#include <cstdlib>
#include <vector>
#include <cuda_runtime.h>

#define CK(x) do { cudaError_t e = (x); if (e != cudaSuccess) { \
    fprintf(stderr, "%s:%d %s\n", __FILE__, __LINE__, cudaGetErrorString(e)); exit(1); } } while (0)
#define R 2
#define TW 32            // tile width  (= blockDim.x)
#define TH 32            // tile height
#define BY 8             // blockDim.y; each thread does TH/BY = 4 rows
#define SW (TW + 2 * R)  // 36
#define SH (TH + 2 * R)  // 36

// Blurs output rows [y0, y1) of a w x h image (whole image: y0=0, y1=h).
__global__ void blur_shared(const unsigned char* __restrict__ in, unsigned char* __restrict__ out,
                            int w, int h, int y0, int y1) {
    __shared__ unsigned char tile[SH][SW];
    int bx = blockIdx.x * TW, by = y0 + blockIdx.y * TH;
    int tid = threadIdx.y * TW + threadIdx.x;

    for (int i = tid; i < SH * SW; i += TW * BY) {  // cooperative, coalesced halo load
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
    int n = argc > 3 ? atoi(argv[3]) : 4096, reps = argc > 4 ? atoi(argv[4]) : 50;
    size_t bytes = (size_t)n * n;
    std::vector<unsigned char> img(bytes), res(bytes);
    FILE* f = fopen(argv[1], "rb");
    if (!f || fread(img.data(), 1, bytes, f) != bytes) { fprintf(stderr, "cannot read %s\n", argv[1]); return 1; }
    fclose(f);

    unsigned char *d_in, *d_out;
    CK(cudaMalloc(&d_in, bytes));
    CK(cudaMalloc(&d_out, bytes));
    CK(cudaMemcpy(d_in, img.data(), bytes, cudaMemcpyHostToDevice));

    dim3 block(TW, BY), grid((n + TW - 1) / TW, (n + TH - 1) / TH);
    blur_shared<<<grid, block>>>(d_in, d_out, n, n, 0, n);  // warm-up
    CK(cudaGetLastError());
    cudaEvent_t a, b;
    CK(cudaEventCreate(&a)); CK(cudaEventCreate(&b));
    CK(cudaEventRecord(a));
    for (int i = 0; i < reps; i++) blur_shared<<<grid, block>>>(d_in, d_out, n, n, 0, n);
    CK(cudaEventRecord(b)); CK(cudaEventSynchronize(b));
    float ms; CK(cudaEventElapsedTime(&ms, a, b));

    CK(cudaMemcpy(res.data(), d_out, bytes, cudaMemcpyDeviceToHost));
    f = fopen(argv[2], "wb"); fwrite(res.data(), 1, bytes, f); fclose(f);
    printf("kernel_ms=%.4f\n", ms / reps);
    cudaFree(d_in); cudaFree(d_out);
    return 0;
}
