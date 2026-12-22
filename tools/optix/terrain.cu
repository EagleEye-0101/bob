// Bob's terrain primitive, adapted from src/mesh.rt and src/render.rt.
// See ../../LICENSE. Keep FP64 and compile with --fmad=false for CPU parity.
#include "terrain.h"

using namespace terrain;
using U64 = unsigned long long;

// Unsigned products reproduce Bob's wrapping signed lattice arithmetic.
static __device__ double hash3(U64 x, U64 y, U64 z) {
    U64 h = x * 73856093 ^ y * 19349663 ^ z * 83492791;
    h = (h ^ (h >> 33)) * 0xff51afd7ed558ccdULL;
    h = (h ^ (h >> 33)) * 0xc4ceb9fe1a85ec53ULL;
    return double((h ^ (h >> 33)) & 0xffffff) / 16777216.0;
}

static __device__ double smooth(double t) {
    return t * t * (3.0 - 2.0 * t);
}

// The erosion term only needs x and y derivatives.
static __device__ double noise(double px, double py, double pz, double &dx, double &dy) {
    double xi = floor(px), yi = floor(py), zi = floor(pz);
    double tx = px - xi, ty = py - yi, tz = pz - zi;
    double fx = smooth(tx), fy = smooth(ty), fz = smooth(tz);
    U64 x = __double2ll_rz(xi), y = __double2ll_rz(yi), z = __double2ll_rz(zi);
    double a = hash3(x, y, z), b = hash3(x + 1, y, z), c = hash3(x, y + 1, z);
    double d = hash3(x + 1, y + 1, z);
    double e = hash3(x, y, z + 1), f = hash3(x + 1, y, z + 1), g = hash3(x, y + 1, z + 1);
    double h = hash3(x + 1, y + 1, z + 1);
    double k1 = b - a, k2 = c - a, k3 = e - a;
    double k4 = d - c - k1, k5 = g - e - k2, k6 = f - e - k1, k7 = h - g - f + e - k4;
    dx = 6.0 * tx * (1.0 - tx) * (k1 + k4 * fy + k6 * fz + k7 * fy * fz);
    dy = 6.0 * ty * (1.0 - ty) * (k2 + k4 * fx + k5 * fz + k7 * fx * fz);
    return a + k1 * fx + k2 * fy + k3 * fz + k4 * fx * fy + k5 * fy * fz + k6 * fz * fx +
           k7 * fx * fy * fz;
}

static __device__ double height(double x, double y, Grid s) {
    double sum = 0, amp = .5, weight = 1, gx = 0, gy = 0;
    for (unsigned i = 0; i < s.octaves; ++i) {
        double dx, dy, n = noise(x, y, s.seed * 3.71 + .5, dx, dy);
        double r = 1.0 - fabs(2.0 * n - 1.0);
        r = r * r * weight;
        weight = fmin(1.0, 2.0 * r);
        gx += dx * amp;
        gy += dy * amp;
        sum +=
            amp * (s.ridged * r + (1.0 - s.ridged) * (2.0 * n - 1.0) / (1.0 + gx * gx + gy * gy));
        double next = x * 1.6 - y * 1.2 + 3.1;
        y = x * 1.2 + y * 1.6 + 7.7;
        x = next;
        amp *= .5;
    }
    return sum;
}

static __device__ void reduce(double lo, double hi, double2 *range) {
    __shared__ double2 partial[256];
    unsigned i = threadIdx.x;
    partial[i] = make_double2(lo, hi);
    for (unsigned stride = blockDim.x / 2; stride; stride /= 2) {
        __syncthreads();
        if (i < stride) {
            partial[i].x = fmin(partial[i].x, partial[i + stride].x);
            partial[i].y = fmax(partial[i].y, partial[i + stride].y);
        }
    }
    if (i == 0) *range = partial[0];
}

extern "C" __global__ void terrain_grid(Grid s, double *v, double2 *ranges) {
    unsigned k = blockIdx.x * blockDim.x + threadIdx.x, w = s.nx + 3;
    double lo = 1e300, hi = -1e300;
    if (k < w * (s.ny + 1)) {
        unsigned i = k % w, ix = i <= s.nx ? i : (s.nx + 2 - i) * s.nx;
        double x = s.sx * (double(ix) / s.nx - .5);
        double y = s.sy * (double(k / w) / s.ny - .5);
        // Last two points close each row along the underside. Keep them
        // out of the min/max used to normalize the noise.
        double z = -(s.fr > 0.0 ? s.height * .03 : 0.0) - s.height * .005;
        if (i <= s.nx) {
            z = height(x / s.scale + .37, y / s.scale + .61, s);
            lo = hi = z;
        }
        v[3 * k] = x;
        v[3 * k + 1] = y;
        v[3 * k + 2] = z;
    }
    reduce(lo, hi, &ranges[blockIdx.x]);
}

extern "C" __global__ void terrain_range(unsigned n, double2 *ranges) {
    double lo = 1e300, hi = -1e300;
    for (unsigned i = threadIdx.x; i < n; i += blockDim.x) {
        lo = fmin(lo, ranges[i].x);
        hi = fmax(hi, ranges[i].y);
    }
    reduce(lo, hi, ranges);
}

extern "C" __global__ void terrain_shape(Grid s, double *v, const double2 *range) {
    unsigned k = blockIdx.x * blockDim.x + threadIdx.x, w = s.nx + 3;
    if (k >= w * (s.ny + 1) || k % w > s.nx) return;
    Point p = get(v, k);
    double h = (p.z - range->x) / fmax(range->y - range->x, 1e-9);
    h = h * sqrt(h) * s.height;
    double edge = fmin(s.sx * .5 - fabs(p.x), s.sy * .5 - fabs(p.y));
    double t = edge / fmax(s.falloff * fmax(s.sx, s.sy), 1e-12);
    h *= smooth(fmin(1.0, fmax(0.0, t)));
    double x = p.x - s.fx, y = p.y - s.fy;
    double d = sqrt(x * x + y * y) / fmax(s.fr, 1e-12);
    double basin = (s.fr > 0.0 ? s.height * .03 : 0.0) * fmax(1.0 - d * d, 0.0);
    v[3 * k + 2] = (h + basin) * smooth(fmin(1.0, fmax(0.0, d - 1.0))) - basin;
}

extern "C" __global__ void terrain_quads(Grid s, const double *v, unsigned *tris,
                                         unsigned *special) {
    unsigned a = blockIdx.x * blockDim.x + threadIdx.x, w = s.nx + 3;
    if (a >= w * s.ny) return;
    unsigned column = a % w, b = column + 1 == w ? a - column : a + 1;
    // Vertices are row-major, but Bob emits the faces one column at a time.
    unsigned q = column * s.ny + a / w;
    unsigned face[] = {a, b, b + w, a + w};
    bool flip = false;
    if (classify(v, face, 4, normal(v, face, 4)) != Convex) {
        special[1 + atomicAdd(special, 1u)] = q;
    } else if (column < s.nx) {
        // Match warped_quad in src/mesh.rt on the top grid. Each cell owns
        // both diagonals. The walls and underside are planar.
        Point p0 = get(v, a), p1 = get(v, b), p3 = get(v, a + w);
        Point d02 = get(v, b + w) - p0, d13 = p3 - p1;
        double l02 = dot(d02, d02), l13 = dot(d13, d13);
        double e = sqrt(l02) + sqrt(l13);
        flip = l13 < l02 && fabs(dot(p1 - p0, cross(d02, p3 - p0))) > 1e-6 * e * e * e;
    }
    tris[6 * q]     = flip ? b : a;
    tris[6 * q + 1] = flip ? b + w : b;
    tris[6 * q + 2] = flip ? a + w : b + w;
    tris[6 * q + 3] = flip ? b : a;
    tris[6 * q + 4] = flip ? a + w : b + w;
    tris[6 * q + 5] = flip ? a : a + w;
}
