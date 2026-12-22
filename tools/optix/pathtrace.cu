// Direct OptiX backend for Bob. Lighting, camera and BRDF conventions adapted
// from Bndrwe/bob src/render.rt, copyright 2026 Andrew, see ../../LICENSE.
#include "scene.h"
#include <optix_device.h>
extern "C" {
__constant__ Params params;
}
#define D static __forceinline__ __device__
using V = float3;
constexpr float PI = 3.14159265358979323846f;
constexpr float INF = 1.e20f;
D V v(float x) {
    return make_float3(x, x, x);
}
D V xyz(float4 x) {
    return make_float3(x.x, x.y, x.z);
}
D V operator+(V a, V b) {
    return make_float3(a.x + b.x, a.y + b.y, a.z + b.z);
}
D V operator-(V a, V b) {
    return make_float3(a.x - b.x, a.y - b.y, a.z - b.z);
}
D V operator-(V a) {
    return make_float3(-a.x, -a.y, -a.z);
}
D V operator*(V a, V b) {
    return make_float3(a.x * b.x, a.y * b.y, a.z * b.z);
}
D V operator*(V a, float b) {
    return a * v(b);
}
D V operator/(V a, float b) {
    return a * (1.f / b);
}
D float dot(V a, V b) {
    return a.x * b.x + a.y * b.y + a.z * b.z;
}
D V cross(V a, V b) {
    return make_float3(a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x);
}
D V unit(V a) {
    return a * rsqrtf(fmaxf(dot(a, a), 1.e-32f));
}
D float maxc(V x) {
    return fmaxf(x.x, fmaxf(x.y, x.z));
}
D float lum(V x) {
    return dot(x, make_float3(.2126f, .7152f, .0722f));
}
D float sq(float x) {
    return x * x;
}
D float sat(float x) {
    return fminf(1.f, fmaxf(0.f, x));
}
D float sqrtpos(float x) {
    return sqrtf(fmaxf(x, 0.f));
}
D V mix(V a, V b, float t) {
    return a + (b - a) * t;
}
D float pow5(float a) {
    return sq(sq(a)) * a;
}
D V limit(V x, float m) {
    float a = maxc(x);
    return m > 0 && a > m ? x * (m / a) : x;
}
D float mis(float pdf, float alt) {
    return sq(pdf) / (sq(pdf) + sq(alt) + 1.e-30f);
}
D float4 sc(int i) {
    return params.scene[i];
}
D unsigned hash32(unsigned x) {
    x ^= x >> 16;
    x *= 0x7feb352du;
    x ^= x >> 15;
    x *= 0x846ca68bu;
    return x ^ (x >> 16);
}
struct Random {
    unsigned state;
    __forceinline__ __device__ float next() {
        state = state * 747796405u + 2891336453u;
        unsigned q = ((state >> ((state >> 28u) + 4u)) ^ state) * 277803737u;
        return float(((q >> 22u) ^ q) >> 8) * 0x1.0p-24f;
    }
};
struct Frame {
    V x, y, z;
    __forceinline__ __device__ Frame(V n) : z(n) {
        float sign = copysignf(1.f, n.z), a = -1.f / (sign + n.z), b = n.x * n.y * a;
        x = make_float3(1.f + sign * n.x * n.x * a, sign * b, -sign * n.x);
        y = make_float3(b, sign + n.y * n.y * a, -n.y);
    }
    __forceinline__ __device__ V toWorld(float a, float b, float c) const {
        return x * a + y * b + z * c;
    }
};
struct Hit {
    unsigned id;
    float t, u, w;
};
extern "C" __global__ void __miss__miss() {
    optixSetPayload_0(~0u);
}
extern "C" __global__ void __closesthit__hit() {
    float2 b = optixGetTriangleBarycentrics();
    optixSetPayload_0(optixGetPrimitiveIndex());
    optixSetPayload_1(__float_as_uint(optixGetRayTmax()));
    optixSetPayload_2(__float_as_uint(b.x));
    optixSetPayload_3(__float_as_uint(b.y));
}
D Hit trace(V o, V d, float tmax, bool shadow = false) {
    unsigned id = ~0u, t = __float_as_uint(tmax), x = 0, y = 0;
    unsigned flags = OPTIX_RAY_FLAG_DISABLE_ANYHIT |
                     (shadow ? unsigned(OPTIX_RAY_FLAG_TERMINATE_ON_FIRST_HIT) : 0u);
    optixTrace(params.gas, o, d, sc(8).x * .1f, tmax, 0.f, 255, flags, 0, 1, 0, id, t, x, y);
    return {id, __uint_as_float(t), __uint_as_float(x), __uint_as_float(y)};
}
struct Material {
    V base, emit;
    float metal, rough, trans, ior, round, opacity, coat, cr, sheen;
};
D Material mat(unsigned i) {
    const float4 *m = params.materials + 4 * i;
    return {xyz(m[0]), xyz(m[2]), m[0].w, fmaxf(.025f, m[1].x), m[1].y, m[1].z, m[1].w, m[2].w,
            m[3].x,    m[3].y,    m[3].z};
}
D float groundT(V o, V d) {
    if (sc(5).w == 0 || fabsf(d.z) < 1.e-9f) return INF;
    float t = (sc(6).w - o.z) / d.z;
    return t > sc(8).x * .1f ? t : INF;
}
// Unpolarized Fresnel reflectance. ratio = incident IOR / transmitted IOR.
D float dielectric(float c, float ratio, float &ct) {
    ct = sqrtpos(1.f - sq(ratio) * (1.f - c * c));
    if (ct == 0.f) return 1.f; // total internal reflection
    float rs = (ratio * c - ct) / (ratio * c + ct);
    float rp = (c - ratio * ct) / (c + ratio * ct);
    return .5f * (sq(rs) + sq(rp));
}
D V visibility(V o, V d, float tmax) {
    if (groundT(o, d) < tmax) return v(0);
    if (sc(9).x == 0.f) return trace(o, d, tmax, true).id == ~0u ? v(1) : v(0);
    V tr = v(1);
    for (int i = 0; i < 12; ++i) {
        Hit h = trace(o, d, tmax);
        if (h.id == ~0u) return tr;
        Material m = mat(params.materialIds[h.id]);
        V pass = v(1 - m.opacity);
        float trans = m.opacity * m.trans * (1 - m.metal);
        if (trans > 0.f) {
            const V *p = params.vertices + 3 * h.id;
            float c = dot(unit(cross(p[1] - p[0], p[2] - p[0])), d), ct;
            bool front = c < 0.f;
            float f = dielectric(sat(fabsf(c)), front ? 1.f / m.ior : m.ior, ct);
            // Cutouts pass untinted. Glass tints only on entry.
            pass = pass + (front ? m.base : v(1)) * (trans * (1.f - f));
        }
        tr = tr * pass;
        if (maxc(tr) < .0001f) return v(0);
        float advance = h.t + sc(8).x;
        o = o + d * advance;
        tmax -= advance;
        if (tmax <= sc(8).x) return tr;
    }
    return v(0);
}
D V shading(Hit h, V d, float radius, V &ng, bool &front) {
    unsigned idx = h.id * 3;
    const V *p = params.vertices + idx, *a = params.normals + idx;
    V g = cross(p[1] - p[0], p[2] - p[0]);
    float weights[3] = {1.f - h.u - h.w, h.u, h.w};
    V n = unit(a[0] * weights[0] + a[1] * h.u + a[2] * h.w);
    if (radius > 0.f) {
        const V *nb = a + params.ntris * 3u;
        float area = sqrtf(dot(g, g));
#pragma unroll
        for (int j = 0; j < 3; ++j) {
            V edge = p[(j + 2) % 3] - p[(j + 1) % 3];
            float dist = weights[j] * area * rsqrtf(fmaxf(dot(edge, edge), 1.e-32f));
            if (dist < radius && dot(nb[j], nb[j]) > .1f)
                n = mix(n, nb[j], .5f * (1.f - dist / radius));
        }
        n = unit(n);
    }
    front = dot(g, d) < 0.f;
    ng = unit(front ? g : -g);
    if (dot(n, ng) < 0) n = -n;
    float cv = -dot(n, d);
    if (cv < .02f) n = unit(n - d * (.02f - cv));
    return n;
}
D float smith(float nv, float a) {
    return 2 * nv / (nv + sqrtf(a * a + (1.f - a * a) * nv * nv));
}
D float ggx(float nh, float a) {
    return sq(a) / (PI * sq(fmaxf(1.e-8f, 1.f + sq(nh) * (sq(a) - 1.f))));
}
D V sampleVisible(Frame f, V wo, float a, float r1, float r2) {
    V vh = unit(make_float3(a * dot(wo, f.x), a * dot(wo, f.y), fmaxf(1.e-6f, dot(f.z, wo))));
    V t1 = dot(vh, vh) - vh.z * vh.z > 1.e-7f ? unit(make_float3(-vh.y, vh.x, 0))
                                              : make_float3(1, 0, 0);
    V t2 = cross(vh, t1);
    float r = sqrtf(r1), phi = 2 * PI * r2, p1 = r * cosf(phi), s = .5f * (1 + vh.z);
    float p2 = (1 - s) * sqrtpos(1 - p1 * p1) + s * r * sinf(phi);
    V nh = t1 * p1 + t2 * p2 + vh * sqrtpos(1 - p1 * p1 - p2 * p2);
    return unit(f.toWorld(a * nh.x, a * nh.y, fmaxf(0, nh.z)));
}
struct Lobe {
    V f0;
    float ps, pc;
};
D Lobe lobe(Material m, float nv) {
    V f0 = mix(v(.04f), m.base, m.metal);
    float fw = pow5(1 - sat(nv)), q = lum(f0), ws = q + (1 - q) * fw,
          wd = (1 - m.metal) * lum(m.base), wc = m.coat * (.04f + .96f * fw);
    float sum = ws + wd + wc + 1.e-6f;
    float pc = m.coat > 0 ? fminf(.5f, fmaxf(.05f, wc / sum)) : 0.f;
    return {f0, fminf(.95f - pc, fmaxf(.1f, ws / sum)), pc};
}
D V eval(Material m, Lobe l, V n, V wo, V wi, float &pdf) {
    pdf = 0;
    float nl = dot(n, wi), nv = dot(n, wo);
    if (nl <= 0 || nv <= 0) return v(0);
    V h = unit(wo + wi);
    float nh = sat(dot(n, h)), vh = sat(dot(wo, h)), r = m.rough, a = r * r;
    float fw = pow5(1 - vh);
    V f = mix(l.f0, v(1), fw);
    float spdf = ggx(nh, a) * smith(nv, a) / (4 * nv);
    V spec = f * (spdf * smith(nl, a));
    if (m.metal > 0) {
        float q0 = 2.297f + nv * (-5.805f + nv * 2.597f), q1 = -4.639f + nv * (16.53f - 8.45f * nv),
              q2 = 2.77f + nv * (-10.374f + 5.775f * nv);
        float e = fmaxf(.25f, sat(1 - a * (q0 + r * (q1 + r * q2))));
        spec = spec * (v(1) + l.f0 * (1 / e - 1));
    }
    V bs = spec + m.base * ((v(1) - f) * (1 - m.metal) + v(fw * m.sheen)) * (nl / PI);
    pdf = (1 - l.ps - l.pc) * nl / PI + l.ps * spdf;
    if (m.coat > 0) {
        float ac = sq(fmaxf(.03f, m.cr)), pc = ggx(nh, ac) * smith(nv, ac) / (4 * nv),
              fc = m.coat * (.04f + .96f * fw);
        bs = bs * (1 - fc) + v(fc * pc * smith(nl, ac));
        pdf += l.pc * pc;
    }
    return bs;
}

// Analytic lights use next-event estimation plus MIS for specular highlights.
D V lightHit(const float4 *l, V o, V d, float tmax, float prev) {
    V direction = xyz(l[1]);
    float dn = -dot(d, direction), size = l[1].w;
    V energy = xyz(l[2]) * l[2].w;
    if (l[0].w == 3 && tmax == INF && dn > l[3].w && l[3].w < 1) {
        float pdf = 1 / (2 * PI * (1 - l[3].w));
        return energy * (pdf * (prev > 0 ? mis(prev, pdf) : 1.f));
    }
    if (l[0].w != 1 || dn <= 1.e-7f) return v(0);
    Frame basis(direction);
    V diff = o - xyz(l[0]);
    float t = dot(diff, direction) / dn;
    if (t <= sc(8).x * .1f || t >= tmax) return v(0);
    V q = diff + d * t;
    if (fmaxf(fabsf(dot(q, basis.x)), fabsf(dot(q, basis.y))) > .5f * size) return v(0);
    float pdf = t * t / (dn * size * size);
    return energy * ((prev > 0 ? mis(prev, pdf) : 1.f) / (PI * size * size));
}
D V direct(const float4 *l, Material m, Lobe lp, V n, V ng, V wo, V p, Random &rng) {
    V direction = xyz(l[1]), wi;
    Frame basis(direction);
    float size = l[1].w, dist = INF, pdf = 0, scale = 1, rad = l[3].x;
    int kind = int(l[0].w);
    if (kind == 3) {
        float c = 1.f - rng.next() * (1 - l[3].w), s = sqrtpos(1 - c * c),
              phi = 2 * PI * rng.next();
        wi = basis.toWorld(s * cosf(phi), s * sinf(phi), -c);
        if (l[3].w < 1) pdf = 1 / (2 * PI * (1 - l[3].w));
    } else {
        V pos = xyz(l[0]);
        if (kind == 1) {
            float a = rng.next() - .5f, b = rng.next() - .5f;
            pos = pos + basis.x * (size * a) + basis.y * (size * b);
        } else if (rad > 0) {
            float c = 2 * rng.next() - 1, s = sqrtpos(1 - c * c), phi = 2 * PI * rng.next();
            pos = pos + make_float3(s * cosf(phi), s * sinf(phi), c) * rad;
        }
        V delta = pos - p;
        float d2 = dot(delta, delta);
        dist = sqrtf(d2);
        if (dist < sc(8).x * 3) return v(0);
        wi = delta / dist;
        float c = -dot(wi, direction);
        if (kind == 1) {
            if (c < 1.e-6f) return v(0);
            pdf = d2 / (c * size * size);
            scale = c / (PI * d2);
        } else {
            scale = 1 / (4 * PI * d2);
            if (kind == 2) {
                float t = sat((c - l[3].y) / fmaxf(1.e-6f, l[3].z - l[3].y));
                scale *= t * t * (3 - 2 * t);
            }
        }
    }
    if (dot(ng, wi) <= 0 || dot(n, wi) <= 0 || scale <= 0) return v(0);
    float alt;
    V brdf = eval(m, lp, n, wo, wi, alt);
    V visible = visibility(p + ng * sc(8).x, wi, dist - sc(8).x);
    return visible * brdf * xyz(l[2]) * (l[2].w * scale * (pdf > 0 ? mis(pdf, alt) : 1.f));
}
D V path(V o, V d, Random &rng) {
    V L = v(0), beta = v(1);
    float prev = 0, eps = sc(8).x, cl = sc(8).y;
    int passes = 0;
    bool diffuseBounce = false, afterOpaque = false;
    for (int depth = 0; depth <= int(params.bounces); ++depth) {
        float gt = groundT(o, d);
        Hit h = trace(o, d, gt);
        bool floorHit = h.id == ~0u && gt != INF;
        float t = h.id == ~0u ? gt : h.t;
        // A light reached through glass after an opaque bounce was already
        // counted by that bounce's transmissive shadow ray.
        if ((depth > 0 || t == INF) && !(afterOpaque && prev == 0.f)) {
            for (unsigned i = 0; i < params.nlights; ++i) {
                const float4 *light = params.lights + 4 * i;
                if (depth == 0 && (light[0].w != 3 || light[1].w == 0)) continue;
                V le = lightHit(light, o, d, t, prev);
                L = L + limit(beta * le, depth >= 2 ? cl : 0.f);
            }
        }
        if (h.id == ~0u && !floorHit) {
            V sky =
                mix(xyz(sc(5)), xyz(sc(d.z > 0 ? 4 : 6)), powf(fabsf(d.z), d.z > 0 ? .6f : .4f));
            L = L + limit(beta * sky * sc(4).w, depth >= 2 ? cl : 0.f);
            break;
        }
        V p = o + d * t, n, ng, wo = -d;
        bool front = true;
        Material m;
        if (floorHit) {
            n = ng = make_float3(0, 0, d.z < 0 ? 1.f : -1.f);
            m = {xyz(sc(7)), v(0), sc(8).z, fmaxf(.025f, sc(7).w), 0, 1.5f, 0, 1, 0, 0, 0};
        } else {
            m = mat(params.materialIds[h.id]);
            if (m.opacity < 1.f && rng.next() >= m.opacity && passes < 16) {
                ++passes;
                o = p + d * eps;
                --depth;
                continue;
            }
            n = shading(h, d, m.round, ng, front);
            if (front) L = L + limit(beta * m.emit, depth >= 2 ? cl : 0.f);
        }
        if (depth == int(params.bounces)) break;
        if (diffuseBounce && m.trans <= 0.f) {
            m.rough = fmaxf(m.rough, .6f);
            m.cr = fmaxf(m.cr, .6f);
        }
        eps = sc(8).x * (1 + sqrtf(dot(p, p)));
        if (m.trans > 0 && rng.next() < m.trans * (1 - m.metal)) {
            float ior = fmaxf(m.ior, 1.f), ratio = front ? 1.f / ior : ior;
            float u = rng.next(), z = rng.next();
            V wh = m.rough <= .03f ? n : sampleVisible(Frame(n), wo, sq(m.rough), u, z);
            float c = sat(dot(wo, wh)), ct;
            if (rng.next() < dielectric(c, ratio, ct)) {
                d = unit(wh * (2 * c) - wo);
                if (dot(d, ng) <= 0.f) break;
            } else {
                d = unit(d * ratio + wh * (ratio * c - ct));
                if (dot(d, ng) >= 0.f) break;
                // Radiance scales by (incident IOR / transmitted IOR)^2.
                beta = beta * sq(ratio);
                if (front) beta = beta * m.base;
            }
            o = p + d * eps;
            prev = 0;
            continue;
        }
        afterOpaque = true;
        Lobe lp = lobe(m, dot(n, wo));
        for (unsigned i = 0; i < params.nlights; ++i) {
            V radiance = direct(params.lights + i * 4, m, lp, n, ng, wo, p, rng);
            L = L + limit(beta * radiance, depth ? cl : 0.f);
        }
        Frame f(n);
        float pick = rng.next(), r1 = rng.next(), r2 = rng.next();
        if (pick < lp.ps + lp.pc) {
            float a = pick < lp.ps ? sq(m.rough) : sq(fmaxf(.03f, m.cr));
            V wh = sampleVisible(f, wo, a, r1, r2);
            d = unit(wh * (2 * dot(wo, wh)) - wo);
        } else {
            diffuseBounce = true;
            float r = sqrtf(r1), phi = 2 * PI * r2;
            d = f.toWorld(r * cosf(phi), r * sinf(phi), sqrtpos(1 - r1));
        }
        if (dot(d, ng) <= 0) break;
        V bsdf = eval(m, lp, n, wo, d, prev);
        if (prev <= 1.e-12f) break;
        beta = limit(beta * bsdf / prev, 20);
        if (depth >= 3) {
            float q = fminf(.95f, fmaxf(.05f, maxc(beta)));
            if (rng.next() > q) break;
            beta = beta / q;
        }
        o = p + ng * eps;
    }
    return L;
}
// Second dispatch after denoising. Apply Bob's display curves on the GPU.
D float agxCurve(float x) {
    float t = sat((log2f(fmaxf(x, 1.e-10f)) + 12.47393f) / 16.5f);
    return (((((15.5f * t - 40.14f) * t + 31.96f) * t - 6.868f) * t + .4298f) * t + .1191f) * t -
           .00232f;
}
D float display(float x, int mode) {
    x = fmaxf(x, 0.f);
    if (mode == 0) {
        // Already above display white here. Avoid inf / inf at high exposure.
        x = fminf(x * .8f, 16.f);
        x = (x * (2.51f * x + .03f)) / (x * (2.43f * x + .59f) + .14f);
    } else if (mode == 1)
        x = powf(x, 2.2f);
    else if (mode == 2)
        x = 1.f - expf(-1.2f * x);
    float s = x <= .0031308f ? 12.92f * x : 1.055f * powf(x, 1.f / 2.4f) - .055f;
    return floorf(sat(s) * 255 + .5f);
}
D float4 tonemap(float4 linear) {
    V x = xyz(linear) * sc(10).x;
    int mode = int(sc(10).y);
    if (mode == 1) {
        float r = agxCurve(dot(x, make_float3(.8425f, .0784f, .0792f)));
        float g = agxCurve(dot(x, make_float3(.0423f, .8785f, .0792f)));
        float b = agxCurve(dot(x, make_float3(.0424f, .0784f, .8791f)));
        x = make_float3(1.1969f * r - .098f * g - .099f * b, -.0529f * r + 1.1519f * g - .099f * b,
                        -.053f * r - .098f * g + 1.1511f * b);
    }
    return make_float4(display(x.x, mode), display(x.y, mode), display(x.z, mode), 255);
}

extern "C" __global__ void __raygen__render() {
    uint3 xy = optixGetLaunchIndex();
    unsigned idx = xy.y * params.width + xy.x;
    if (params.count == 0) {
        params.image[idx] = tonemap(params.image[idx]);
        return;
    }
    float aspect = float(params.width) / params.height;
    V eye = xyz(sc(0)), fwd = xyz(sc(1)), right = xyz(sc(2)), up = xyz(sc(3));
    V result = params.start > 0 ? xyz(params.image[idx]) : v(0);
    V sum = v(0);
    for (unsigned j = params.start; j < params.start + params.count; ++j) {
        Random rng = {hash32(idx ^ hash32(j + params.seed * 0x9e3779b9u))};
        float px = ((xy.x + rng.next()) * 2 / params.width - 1) * aspect;
        float py = 1 - (xy.y + rng.next()) * 2 / params.height;
        V off = right * px + up * py;
        float ortho = sc(3).w;
        V o = ortho > 0 ? eye + off * ortho : eye, d = ortho > 0 ? fwd : unit(fwd + off * sc(0).w);
        if (sc(1).w > 0 && ortho <= 0) {
            V fp = eye + d * (sc(2).w / dot(d, fwd));
            float r = sc(1).w * .5f * sqrtf(rng.next()), a = 2 * PI * rng.next();
            o = o + right * (r * cosf(a)) + up * (r * sinf(a));
            d = unit(fp - o);
        }
        V sample = path(o, d, rng);
        if (isfinite(sample.x) && isfinite(sample.y) && isfinite(sample.z)) sum = sum + sample;
    }
    result = result + sum / float(params.total);
    params.image[idx] = make_float4(result.x, result.y, result.z, 1.f);
}
