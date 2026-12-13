// Part III v1 - NAIVE 5x5 box blur: one thread per output pixel, all 25 neighbours
// read straight from global memory, edges clamped.
// Usage: ./naive image.raw out.raw [size=4096] [reps=50]
#include <cstdio>
#include <cstdlib>
#include <vector>
#include <cuda_runtime.h>

#define CK(x) do { cudaError_t e = (x); if (e != cudaSuccess) { \
    fprintf(stderr, "%s:%d %s\n", __FILE__, __LINE__, cudaGetErrorString(e)); exit(1); } } while (0)
#define R 2  // radius: 5x5 window

__global__ void blur_naive(const unsigned char* in, unsigned char* out, int w, int h) {
    int x = blockIdx.x * blockDim.x + threadIdx.x;
    int y = blockIdx.y * blockDim.y + threadIdx.y;
    if (x >= w || y >= h) return;
    int sum = 0;
    for (int dy = -R; dy <= R; dy++)
        for (int dx = -R; dx <= R; dx++) {
            int yy = min(max(y + dy, 0), h - 1), xx = min(max(x + dx, 0), w - 1);
            sum += in[yy * w + xx];
        }
    out[y * w + x] = (sum + 12) / 25;  // rounded mean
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

    dim3 block(16, 16), grid((n + 15) / 16, (n + 15) / 16);
    blur_naive<<<grid, block>>>(d_in, d_out, n, n);  // warm-up
    CK(cudaGetLastError());
    cudaEvent_t a, b;
    CK(cudaEventCreate(&a)); CK(cudaEventCreate(&b));
    CK(cudaEventRecord(a));
    for (int i = 0; i < reps; i++) blur_naive<<<grid, block>>>(d_in, d_out, n, n);
    CK(cudaEventRecord(b)); CK(cudaEventSynchronize(b));
    float ms; CK(cudaEventElapsedTime(&ms, a, b));

    CK(cudaMemcpy(res.data(), d_out, bytes, cudaMemcpyDeviceToHost));
    f = fopen(argv[2], "wb"); fwrite(res.data(), 1, bytes, f); fclose(f);
    printf("kernel_ms=%.4f\n", ms / reps);
    cudaFree(d_in); cudaFree(d_out);
    return 0;
}
