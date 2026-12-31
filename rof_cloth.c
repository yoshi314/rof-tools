/* The solver of rof_cloth.py.  Build: make cloth
   Follows the program's own steps (one per frame, 1/60 s): move the particles, pull the links together, collide, then turn the
   bones to their particles. Matrices are 3 rows of 4, column vectors; quaternions are x y z w; lengths are cm. */
#include <math.h>
#include <string.h>
#define H (1. / 60)

typedef double M34[12];
typedef struct { const double *v; long step; } Track;                      /* step 0: the same value in every frame */
typedef struct {
    int parent, root, first, links, prims, prim0, flags, linked, away, pad;     /* parent: particle, or -1; root: its place comes from 'base' */
    double mass, radius, pull, drag, drag2, stiff;
    Track pose;                                                            /* animated place 3, rotation 4, size 3 */
    int anchor, pad2; Track base;                                          /* roots: the bone above, relative to the particle 'anchor' (-1: world) */
    double pos[3], old[3], vel[3], sum[3], rub, damp, t[3], q[4], aq[4], s[3]; int hit, pad3; M34 w;
} Particle;
typedef struct { int a, b, soft, collide, shift, pad; double k, radius, rub, bounce, from, to, off[3], rest; } Link;
typedef struct { int kind, owner, anchor, pad; double v[4], rub, bounce; Track place; M34 w; } Shape;   /* kind: 0 box, 1 ball, 2 capsule, 3 plane, -1 nothing */
typedef struct { int first, count, links, nlinks, shapes, nshapes, prims, nprims; double gravity, pull, drag, wind; unsigned seed, pad; } Manager;
typedef struct { int kind /* 0 world, 1 ball, 2 circle */, pad; Track accel, range, size, fade, place; } Wind;

static double dot(const double *a, const double *b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
static double len(const double *a) { return sqrt(dot(a, a)); }
static void sub(double *r, const double *a, const double *b) { for (int i = 0; i < 3; i++) r[i] = a[i] - b[i]; }
static void cross(double *r, const double *a, const double *b) { double x = a[1] * b[2] - a[2] * b[1], y = a[2] * b[0] - a[0] * b[2], z = a[0] * b[1] - a[1] * b[0]; r[0] = x; r[1] = y; r[2] = z; }
static double clamp(double x) { return x < 0 ? 0 : x > 1 ? 1 : x; }
static void column(double *r, const double *m, int c) { for (int i = 0; i < 3; i++) r[i] = m[4 * i + c]; }
static void mul(double *r, const double *a, const double *b)
{
    M34 m;
    for (int i = 0; i < 3; i++) for (int j = 0; j < 4; j++) m[4 * i + j] = a[4 * i] * b[j] + a[4 * i + 1] * b[4 + j] + a[4 * i + 2] * b[8 + j] + (j == 3 ? a[4 * i + 3] : 0);
    memcpy(r, m, sizeof m);
}
static int inverse(double *r, const double *m, const double *p)            /* r = m^-1 p */
{
    double c0[3], c1[3], c2[3], d[3], t[3], x[3]; column(c0, m, 0); column(c1, m, 1); column(c2, m, 2);
    for (int i = 0; i < 3; i++) d[i] = p[i] - m[4 * i + 3];
    cross(t, c1, c2); double det = dot(c0, t); if (fabs(det) < 1e-12) return 0;
    x[0] = dot(d, t) / det; cross(t, c2, c0); x[1] = dot(d, t) / det; cross(t, c0, c1); x[2] = dot(d, t) / det; memcpy(r, x, sizeof x); return 1;
}
static void unit(double *q) { double n = sqrt(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3]); if (n > 0) for (int i = 0; i < 4; i++) q[i] /= n; }
static void qmul(double *r, const double *a, const double *b)
{
    double x[4] = { a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1], a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0],
                    a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3], a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2] };
    memcpy(r, x, sizeof x);
}
static void slerp(double *a, const double *b, double s)
{
    double d = a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3], g = d < 0 ? -1 : 1, u = 1 - s, v = s; d = fabs(d);
    if (d < .999999) { double w = acos(d), n = sin(w); u = sin(u * w) / n; v = sin(v * w) / n; }
    for (int i = 0; i < 4; i++) a[i] = u * a[i] + v * g * b[i];
    unit(a);
}
static void world(Particle *p, const double *up)                           /* the matrix of the bone: up * place * rotation * size */
{
    double x = p->q[0], y = p->q[1], z = p->q[2], w = p->q[3];
    M34 m = { (1 - 2 * (y * y + z * z)) * p->s[0], 2 * (x * y - z * w) * p->s[1], 2 * (x * z + y * w) * p->s[2], p->t[0],
              2 * (x * y + z * w) * p->s[0], (1 - 2 * (x * x + z * z)) * p->s[1], 2 * (y * z - x * w) * p->s[2], p->t[1],
              2 * (x * z - y * w) * p->s[0], 2 * (y * z + x * w) * p->s[1], (1 - 2 * (x * x + y * y)) * p->s[2], p->t[2] };
    mul(p->w, up, m);
}
static const double *place(double *r, const Track *t, long f, const Particle *all, int anchor)
{
    const double *m = t->v + 12 * f * t->step; if (anchor < 0) memcpy(r, m, sizeof(M34)); else mul(r, all[anchor].w, m); return r;
}

/* ---- links ---------------------------------------------------------- */
static void pull(Particle *a, Particle *b, const Link *l)
{
    double d[3], n, c, wa = b->mass, wb = a->mass; int fa = a->flags & 1, fb = b->flags & 1;
    sub(d, b->pos, a->pos); n = len(d); c = n - l->rest; if (l->soft) c *= l->k * H;
    if (fa) { wa = 0; wb = 1; } else if (fb) { wa = 1; wb = 0; }
    if (wa == 0 && wb == 0) wa = wb = .5; else { double s = wa + wb; wa /= s; wb /= s; }
    if (n < 1e-6) return;
    for (int i = 0; i < 3; i++) { a->pos[i] += d[i] / n * c * wa; b->pos[i] -= d[i] / n * c * wb; }
}

/* ---- link against shape: normal out of the shape, how deep, where on the link (0 to 1) ---- */
static double square(const double *o, const double *d, const double *h, double t, double *near)
{
    double r = 0; for (int i = 0; i < 3; i++) { double x = o[i] + t * d[i], y = x < -h[i] ? -h[i] : x > h[i] ? h[i] : x; near[i] = y; r += (x - y) * (x - y); } return r;
}
static double slope(const double *o, const double *d, const double *h, double t)
{
    double r = 0; for (int i = 0; i < 3; i++) { double x = o[i] + t * d[i]; if (x > h[i]) r += (x - h[i]) * d[i]; else if (x < -h[i]) r += (x + h[i]) * d[i]; } return r;
}
static int touch(const Shape *s, const double *p, const double *d, double radius, double *n, double *depth, double *where)
{
    double c[3], o[3], t = 0, dd = dot(d, d), x[3]; column(c, s->w, 3);
    if (s->kind < 0 || s->kind == 3) return 0;
    if (s->kind == 0) {
        double lo = -1e30, hi = 1e30, q[3], e[3], near[3], u[3][3], r2; int inside = 1; sub(o, p, c);
        for (int i = 0; i < 3; i++) { column(u[i], s->w, i); double m = len(u[i]); if (m > 0) for (int k = 0; k < 3; k++) u[i][k] /= m; q[i] = dot(u[i], o); e[i] = dot(u[i], d); }
        for (int i = 0; i < 3; i++) {
            if (fabs(e[i]) < 1e-12) { if (fabs(q[i]) > s->v[i]) inside = 0; continue; }
            double a = (-s->v[i] - q[i]) / e[i], b = (s->v[i] - q[i]) / e[i]; if (a > b) { double y = a; a = b; b = y; } if (a > lo) lo = a; if (b < hi) hi = b;
        }
        if (dd < 1e-12) t = 0;
        else if (inside && lo <= hi) t = clamp(hi);                        /* the line goes through the box: where it leaves */
        else if (slope(q, e, s->v, 0) >= 0) t = 0;
        else if (slope(q, e, s->v, 1) <= 0) t = 1;
        else { double a = 0, b = 1; for (int i = 0; i < 48; i++) { t = (a + b) / 2; if (slope(q, e, s->v, t) > 0) b = t; else a = t; } }
        r2 = square(q, e, s->v, t, near); if (radius * radius < r2) return 0;
        if (r2 >= 1e-6) { double l = sqrt(r2), g[3]; for (int i = 0; i < 3; i++) g[i] = (q[i] + t * e[i] - near[i]) / l; for (int k = 0; k < 3; k++) n[k] = g[0] * u[0][k] + g[1] * u[1][k] + g[2] * u[2][k]; *depth = radius - l; }
        else {                                                             /* inside: out through the nearest face */
            int b = 0; double best = 1e30; for (int i = 0; i < 3; i++) { double y = s->v[i] - fabs(near[i]); if (y < best) { best = y; b = i; } }
            for (int k = 0; k < 3; k++) n[k] = near[b] < 0 ? -u[b][k] : u[b][k];
            *depth = best + radius;
        }
        *where = t; return 1;
    }
    double v[3] = { 0, 0, 0 }, u = 0, R = s->v[s->kind == 2] + radius, l;
    if (s->kind == 2) { column(v, s->w, 0); for (int i = 0; i < 3; i++) v[i] *= s->v[0]; }
    double vv = dot(v, v), vd = dot(v, d), vo, no; sub(o, p, c); vo = dot(v, o); no = dot(d, o);
    if (dd < 1e-12) { t = 0; u = vv > 1e-12 ? clamp(vo / vv) : 0; }
    else if (vv < 1e-12) t = clamp(-no / dd);
    else {
        double det = vv * dd - vd * vd; u = det > 1e-9 * vv * dd ? clamp((vo * dd - no * vd) / det) : 0; t = (u * vd - no) / dd;
        if (t < 0) { t = 0; u = clamp(vo / vv); } else if (t > 1) { t = 1; u = clamp((vo + vd) / vv); }
    }
    for (int i = 0; i < 3; i++) x[i] = o[i] + t * d[i] - u * v[i];
    l = len(x); if (R * R < l * l) return 0;
    for (int i = 0; i < 3; i++) n[i] = l * l < 1e-6 ? 0 : x[i] / l;
    *depth = R - l; *where = t; return 1;
}
static void answer(const Manager *m, const Link *l, const Shape *s, Particle *a, Particle *b, const double *n, double depth, double t)
{
    double rest = 2 * m->gravity / 3600, c = depth, k = len(n);
    if (depth > rest || dot(a->vel, a->vel) / 3600 > rest * rest) c *= 1 + s->bounce * l->bounce;
    for (int i = 0; i < 3; i++) { double u = k > 1e-6 ? n[i] / k : n[i]; a->sum[i] += u; b->sum[i] += u; }
    a->rub += s->rub * l->rub; b->rub += s->rub * l->rub;
    double fa = 0, fb = 0;
    if (a->flags & 1) { if (b->flags & 1) return; fb = t < .01 ? 100 : 1 / t; }
    else if (b->flags & 1) fa = t > .99 ? 100 : 1 / (1 - t);
    else { double q = a->mass + b->mass > 0 ? a->mass / (a->mass + b->mass) : .5; fa = 1 + (q - t) * q; fb = 1 + (q - 1) * (q - t); }
    for (int i = 0; i < 3; i++) { a->pos[i] += n[i] * c * fa; b->pos[i] += n[i] * c * fb; }
}

/* ---- a particle and the shape that holds it: boxes, balls and capsules keep it inside, planes on their upper side ---- */
static int hold(const Shape *s, double *p, double radius)
{
    double c[3], u[3], o[3]; if (s->kind < 0) return 0;
    column(c, s->w, 3); sub(o, p, c);
    if (s->kind == 3) {
        column(u, s->w, 1); double k = len(u); if (k < 1e-6) return 0;
        for (int i = 0; i < 3; i++) u[i] /= k;
        k = dot(o, u); if (radius < k) return 0;
        for (int i = 0; i < 3; i++) p[i] -= (k - radius) * u[i];
        return 1;
    }
    if (s->kind == 0) {
        double g = 0, q[3]; int hit = 0; memcpy(q, p, sizeof q);
        for (int i = 0; i < 3; i++) {
            column(u, s->w, i); double k = len(u), x; if (k > 0) for (int j = 0; j < 3; j++) u[j] /= k;
            x = dot(o, u); g = x - radius < -s->v[i] ? radius - s->v[i] : x + radius > s->v[i] ? s->v[i] - radius : x;
            if (g != x) { hit = 1; for (int j = 0; j < 3; j++) q[j] += (g - x) * u[j]; }
        }
        if (hit) memcpy(p, q, sizeof q);
        return hit;
    }
    double t = 0, l, far; if (s->kind == 2) { column(u, s->w, 0); for (int i = 0; i < 3; i++) u[i] *= s->v[0]; double k = dot(u, u); t = k > 1e-12 ? clamp(dot(o, u) / k) : 0; for (int i = 0; i < 3; i++) o[i] -= t * u[i]; }
    l = len(o); far = l - (s->v[s->kind == 2] - radius); if (far < 0 || l < 1e-6) return 0;
    for (int i = 0; i < 3; i++) p[i] -= o[i] / l * far;
    return 1;
}

/* ---- one step of one manager --------------------------------------- */
static void finish(Particle *p)
{
    if (!(p->flags & 1)) column(p->pos, p->w, 3);
    for (int i = 0; i < 3; i++) p->vel[i] = (p->pos[i] - p->old[i]) / H;
    if (p->rub > 0) {
        double n[3], k = len(p->sum), v, r = p->rub < 1 ? p->rub : 1; for (int i = 0; i < 3; i++) n[i] = k > 1e-6 ? p->sum[i] / k : p->sum[i];
        v = dot(p->vel, n); for (int i = 0; i < 3; i++) p->vel[i] = (p->vel[i] - v * n[i]) * (1 - r) + v * n[i];
    }
    if (p->hit) for (int i = 0; i < 3; i++) p->vel[i] *= p->damp;
}
static void turn(Particle *q, const Particle *p)                           /* turn bone q so that p's bone starts where p is */
{
    double c[3], a[3], b, x, d[4]; if (!inverse(c, q->w, p->pos)) return;
    b = len(c); x = len(p->t); if (b < 1e-6 || x < 1e-6) return;
    cross(a, p->t, c); double s = len(a) / (b * x), g = dot(p->t, c) / (b * x), w = atan2(s, g); if (s < 1e-9) return;
    for (int i = 0; i < 3; i++) d[i] = a[i] / (s * b * x) * sin(w / 2);
    d[3] = cos(w / 2); qmul(q->q, q->q, d); unit(q->q);
}
static double at(const Track *t, long f) { return t->v ? t->v[f * t->step] : 0; }
static void blow(Particle *P, Manager *m, const Wind *W, long winds, long f)       /* every wind moves the particles by itself, with a new strength each time */
{
    unsigned r = m->seed; m->seed += 0x56b46fd1u;
    for (Particle *p = P; p < P + m->count; p++) {
        if (!(p->flags & 0x80) || p->flags & 1) continue;
        double sum[3] = { 0, 0, 0 };
        for (const Wind *w = W; w < W + winds; w++) {
            const double *m4 = w->place.v + 12 * f * w->place.step; double d[3], c[3], x, size = at(&w->size, f), fade = at(&w->fade, f);
            r = r * 0x19660du + 0x3c6ef35fu; x = at(&w->accel, f) + (r & 0x7fffff) / 8388608. * at(&w->range, f);
            if (w->kind == 1) {                                               /* away from its centre; a negative size makes it turn around it */
                column(c, m4, 3); sub(d, p->pos, c); double n = dot(d, d), l = sqrt(n);
                if (size < 0) { double z = d[2]; d[2] = d[0]; d[0] = -z; }
                if (l > 1e-6) for (int i = 0; i < 3; i++) d[i] /= l;
                x *= size || n > 0 ? size * size / (size * size + n) : 0;
            } else {
                column(d, m4, 1); double l = len(d); if (l > 1e-6) for (int i = 0; i < 3; i++) d[i] /= l;
                if (w->kind == 2) {
                    if (!inverse(c, m4, p->pos) || c[0] * c[0] + c[2] * c[2] > size * size) continue;
                    x *= fade ? fade * fade / (fade * fade + dot(c, c)) : 0;
                }
            }
            for (int i = 0; i < 3; i++) sum[i] += x * d[i];
        }
        for (int i = 0; i < 3; i++) p->pos[i] += H / (p->mass > 0 ? p->mass : 1) * m->wind * sum[i];
    }
}

static void step(Particle *all, Manager *m, Link *L, const int *lists, const int *own, Shape *S, const Wind *W, long winds, long f, int me)
{
    Particle *P = all + m->first, *e = P + m->count, *p; M34 up;
    for (p = P; p < e; p++) {
        memcpy(p->old, p->pos, sizeof p->old); p->rub = 0; p->hit = 0; p->sum[0] = p->sum[1] = p->sum[2] = 0; p->damp = .8;
        world(p, p->root ? place(up, &p->base, f, all, p->anchor) : all[p->parent].w);
        if (p->flags & 1) { column(p->pos, p->w, 3); continue; }
        double a[3] = { 0, p->flags & 2 ? -m->gravity : 0, 0 };
        if (p->flags & 4 && p->mass > 0) for (int i = 0; i < 3; i++) {
            double v = p->vel[i], x = v * m->drag * (p->drag / p->mass + fabs(v) * p->drag2 / p->mass), most = fabs(v) / H; a[i] -= x > most ? most : x < -most ? -most : x;
        }
        for (int i = 0; i < 3; i++) { p->vel[i] += a[i] * H; p->pos[i] += p->vel[i] * H; }
    }
    if (winds && m->wind) blow(P, m, W, winds, f);
    for (Link *l = L + m->links; l < L + m->links + m->nlinks; l++) if (!(all[l->a].flags & all[l->b].flags & 1)) pull(all + l->a, all + l->b, l);
    for (p = P; p < e; p++) {
        for (Link *l = L + p->first; l < L + p->first + p->links; l++) {
            Particle *b = all + l->b;
            if (l->collide) for (int i = 0; i < m->nshapes; i++) {
                const Shape *s = S + lists[m->shapes + i]; double a0[3], d[3], n[3], depth, t; if (s->owner == me && (p->flags | b->flags) & 1) continue;
                sub(d, b->pos, p->pos); memcpy(a0, p->pos, sizeof a0);
                if (l->shift) for (int k = 0; k < 3; k++) a0[k] += dot(p->w + 4 * k, l->off);
                for (int k = 0; k < 3; k++) { a0[k] += l->from * d[k]; d[k] *= l->to - l->from + 1; }
                if (!touch(s, a0, d, l->radius, n, &depth, &t)) continue;
                answer(m, l, s, p, b, n, depth, t); if (s->owner == me) { p->hit |= 1; b->hit |= 1; }
            }
            if (p->hit || b->hit) { if (!b->root && all + b->parent == p) b->hit |= 2; if (!p->root && all + p->parent == b) p->hit |= 2; pull(p, b, l); }
        }
        if (!(p->flags & 1)) for (int i = 0; i < p->prims; i++) {
            const Shape *s = S + lists[m->prims + own[p->prim0 + i]]; if (hold(s, p->pos, p->radius)) { p->rub += s->rub; if (s->owner == me) p->hit |= 1; }
        }
    }
    for (p = P; p < e; p++) {
        Particle *q = p->root ? 0 : all + p->parent; const double *u = q ? q->w : place(up, &p->base, f, all, p->anchor);
        if (!q) {
            if (p->flags & 32) memcpy(p->q, p->aq, sizeof p->q);
            if (!p->linked && !(p->flags & 1)) inverse(p->t, u, p->pos);
            world(p, u); continue;
        }
        if (p->hit & 2) p->damp = p->damp * .9 > .6 ? p->damp * .9 : .6;
        if (!p->linked && !(p->flags & 1)) inverse(p->t, q->w, p->pos);
        else if (p->linked) {
            M34 v; const double *uq = q->root ? place(v, &q->base, f, all, q->anchor) : all[q->parent].w; world(q, uq);
            if (p->away) turn(q, p);
            if (q->flags & 8) slerp(q->q, q->aq, q->stiff);
            if (m->pull * q->pull > 1e-6) slerp(q->q, q->aq, m->pull * q->pull < 1 ? m->pull * q->pull : 1);
            world(q, uq); finish(q);
        }
        if (p->flags & 32) memcpy(p->q, p->aq, sizeof p->q);
        world(p, q->w);
    }
    for (p = P; p < e; p++) finish(p);
}

/* start: 1 = begin again from the animation with warm[f] more steps; 2 = stand still. out: place 3, rotation 4 per frame and particle */
long cloth(long frames, long n, Particle *P, long managers, Manager *M, Link *L, const int *lists, const int *own, long shapes, Shape *S,
           long winds, const Wind *W, const int *mode, const int *warm, float *out)
{
    M34 up;
    for (long f = 0; f < frames; f++) {
        int still = mode[f] & 2 && f && !(mode[f] & 1), again = mode[f] & 1 || !f, carry = !again && !still && mode[f] & 4;
        if (!still) {
            for (long i = 0; i < n; i++) {
                Particle *p = P + i; const double *v = p->pose.v + 10 * f * p->pose.step; memcpy(p->t, v, sizeof p->t); memcpy(p->aq, v + 3, sizeof p->aq); memcpy(p->s, v + 7, sizeof p->s);
                if (again || carry) {
                    memcpy(p->q, p->aq, sizeof p->q); world(p, p->root ? place(up, &p->base, f, P, p->anchor) : P[p->parent].w);
                    column(p->pos, p->w, 3); memset(p->vel, 0, sizeof p->vel);
                }
            }
            for (long i = 0; i < shapes; i++) place(S[i].w, &S[i].place, f, P, S[i].anchor);
            for (int k = again ? warm[f] : 1; k > 0; k--) for (long i = 0; i < managers; i++) step(P, M + i, L, lists, own, S, W, winds, f, (int)i);
            if (mode[f] & 4) for (long i = 0; i < n; i++) memset(P[i].vel, 0, sizeof P[i].vel);      /* the game takes no speed from such a frame */
        }
        for (long i = 0; i < n; i++, out += 7) { for (int k = 0; k < 3; k++) out[k] = (float)P[i].t[k]; for (int k = 0; k < 4; k++) out[3 + k] = (float)P[i].q[k]; }
    }
    return 0;
}
long cloth_sizes(int i) { return i == 0 ? sizeof(Particle) : i == 1 ? sizeof(Link) : i == 2 ? sizeof(Shape) : i == 3 ? sizeof(Manager) : sizeof(Wind); }
