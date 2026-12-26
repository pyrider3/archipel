// Asks the compositor to draw the liquid glass behind a surface itself, in the same frame as what is behind it.
// Only niri with niri/glass/niri.patch can. The flow of the glass keeps step with the screen, or it shows as jerks: from version
// 3 on niri does that itself, before that it is driven from here, once per picture.
#include <math.h>
#include <string.h>
#include <time.h>
#include <gdk/wayland/gdkwayland.h>
#include "glass.h"

enum { X, Y, W, H, RADIUS, ALPHA, SHADE, SMOKE, DARK, LIGHT, TIME, STIR, COVER, COUNT };

struct lens {
    GdkSurface *gs;                 // kept alive by us; its wl_surface comes and goes with the window
    struct wl_surface *surface;     // the one all this belongs to
    struct wl_callback *frame;      // the next picture
    double want[COUNT], now[COUNT]; // what was asked for; what is shown: brightness follows softly
    double at, pace;                // when it was sent last; seconds of flow per second
    int on, skip, wait;             // skip: one step of the flow every so many pictures
};

static struct wl_display *dpy;
static struct wl_event_queue *queue;
static struct archipel_glass_v1 *glass;

static double seconds(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec * 1e-9; }

static void add(void *d, struct wl_registry *r, uint32_t n, const char *i, uint32_t v) {
    if (!strcmp(i, archipel_glass_v1_interface.name)) glass = wl_registry_bind(r, n, &archipel_glass_v1_interface, v < 5 ? v : 5);
}
static void del(void *d, struct wl_registry *r, uint32_t n) {}
static const struct wl_registry_listener reg_l = {add, del};

// Our events are read from the connection by GTK; this hands them on from within its main loop.
static gboolean ready(GSource *s, int *timeout) {
    if (timeout) *timeout = -1;
    if (wl_display_prepare_read_queue(dpy, queue) == -1) return TRUE;
    wl_display_cancel_read(dpy);
    return FALSE;
}
static gboolean check(GSource *s) { return ready(s, NULL); }
static gboolean run(GSource *s, GSourceFunc f, gpointer d) { wl_display_dispatch_queue_pending(dpy, queue); return G_SOURCE_CONTINUE; }
static GSourceFuncs source = {ready, check, run, NULL};

// The version of the protocol, 0 when the compositor cannot
int lens_start(struct wl_display *display) {
    if (dpy) return glass ? (int)archipel_glass_v1_get_version(glass) : 0;
    dpy = display;
    queue = wl_display_create_queue(dpy);
    struct wl_display *w = wl_proxy_create_wrapper(dpy);
    wl_proxy_set_queue((struct wl_proxy *)w, queue);
    struct wl_registry *r = wl_display_get_registry(w);
    wl_proxy_wrapper_destroy(w);
    wl_registry_add_listener(r, &reg_l, NULL);
    wl_display_roundtrip_queue(dpy, queue);
    wl_registry_destroy(r);
    if (!glass) return 0;
    GSource *s = g_source_new(&source, sizeof *s);
    g_source_set_priority(s, G_PRIORITY_HIGH);          // before the islands draw: the flow must not wait for them
    g_source_attach(s, NULL);
    return archipel_glass_v1_get_version(glass);
}

struct lens *lens_new(void) { return g_new0(struct lens, 1); }

static struct wl_surface *surface_of(struct lens *l) {
    return l->gs && !gdk_surface_is_destroyed(l->gs) && gdk_surface_get_mapped(l->gs) ? gdk_wayland_surface_get_wl_surface(l->gs) : NULL;
}

static void forget(struct lens *l) {
    if (l->frame) { wl_callback_destroy(l->frame); l->frame = NULL; }
    l->surface = NULL;
    l->on = 0;
}

// Is the brightness still on its way?
static int settled(struct lens *l) {
    for (int i = SHADE; i <= LIGHT; i++) if (fabs(l->want[i] - l->now[i]) > .002) return 0;
    return l->want[STIR] < .01 && l->now[STIR] < .01;
}

static void send(struct lens *l, int snap) {
    double t = seconds(), dt = fmin(.1, t - l->at), soft = snap ? 1 : 1 - exp(-dt / .12), quick = snap ? 1 : 1 - exp(-dt / .035);
    for (int i = 0; i < COUNT; i++)
        if (i != SMOKE && i != DARK && i != LIGHT && i != SHADE && i != STIR) l->now[i] = l->want[i];
    l->now[SHADE] += (l->want[SHADE] - l->now[SHADE]) * quick;
    l->now[STIR] += (l->want[STIR] - l->now[STIR]) * quick;
    for (int i = SMOKE; i <= LIGHT; i++) l->now[i] += (l->want[i] - l->now[i]) * soft;
    l->want[STIR] *= exp(-dt / .35);
    l->at = t;
    int own = archipel_glass_v1_get_version(glass) >= 3;
    wl_fixed_t f[COUNT];
    for (int i = 0; i < COUNT; i++) f[i] = wl_fixed_from_double(i == TIME ? (own ? -l->pace : fmod(t * l->pace, 2000)) : l->now[i]);
    archipel_glass_v1_set(glass, l->surface, f[0], f[1], f[2], f[3], f[4], f[5], f[6], f[7], f[8], f[9], f[10], f[11], f[12]);
}

static void shown(void *d, struct wl_callback *c, uint32_t ms);
static const struct wl_callback_listener frame_l = {shown};

static void await(struct lens *l) {
    if (l->frame) return;
    struct wl_surface *w = wl_proxy_create_wrapper(l->surface);
    wl_proxy_set_queue((struct wl_proxy *)w, queue);
    l->frame = wl_surface_frame(w);
    wl_proxy_wrapper_destroy(w);
    wl_callback_add_listener(l->frame, &frame_l, l);
}

// A picture went to the screen: one step of the flow for the next one. Nothing of the island is drawn for it.
static void shown(void *d, struct wl_callback *c, uint32_t ms) {
    struct lens *l = d;
    wl_callback_destroy(c);
    l->frame = NULL;
    if (!l->on) return;
    if (surface_of(l) != l->surface) { forget(l); return; }
    if (++l->wait >= l->skip) { l->wait = 0; send(l, 0); }
    if (archipel_glass_v1_get_version(glass) < 3 || !settled(l)) await(l);
    wl_surface_commit(l->surface);
    wl_display_flush(dpy);
}

// Glass with the picture that is being drawn now. snap: do not ease in the brightness. 0: there is no surface.
int lens_set(struct lens *l, GdkSurface *gs, const double *v, double pace, int skip, int snap) {
    if (gs != l->gs) { forget(l); g_clear_object(&l->gs); l->gs = g_object_ref(gs); }
    struct wl_surface *s = surface_of(l);
    if (!s) { forget(l); return 0; }
    if (s != l->surface) { forget(l); l->surface = s; snap = 1; }
    double stir = l->want[STIR];
    memcpy(l->want, v, sizeof l->want);
    if (v[STIR] < 0) l->want[STIR] = stir;
    l->pace = pace;
    l->skip = skip < 1 ? 1 : skip;
    l->on = 1;
    send(l, snap);
    await(l);
    return 1;
}

// How bright it is behind the glass has changed: goes out with the next step of the flow.
void lens_want(struct lens *l, const double *v) {
    double stir = l->want[STIR];
    memcpy(l->want, v, sizeof l->want);
    l->want[STIR] = stir;
    if (!l->on || l->frame || settled(l) || surface_of(l) != l->surface) return;
    l->at = seconds() - .006;                           // it had come to rest: start again from here
    await(l);
    wl_surface_commit(l->surface);
    wl_display_flush(dpy);
}

// From version 2 on: bend x y, band x y, flow, glint, veil, blur
void lens_tune(struct lens *l, const double *v) {
    if (!l->on || surface_of(l) != l->surface) return;
    wl_fixed_t f[8];
    for (int i = 0; i < 8; i++) f[i] = wl_fixed_from_double(v[i]);
    archipel_glass_v1_tune(glass, l->surface, f[0], f[1], f[2], f[3], f[4], f[5], f[6], f[7]);
}

// From version 5 on: one of several bodies that melt together (x y w h radius melt; no width: it is gone), with the next picture
void lens_shape(struct lens *l, int index, int group, const double *v) {
    if (!l->on || surface_of(l) != l->surface || archipel_glass_v1_get_version(glass) < 5) return;
    wl_fixed_t f[6];
    for (int i = 0; i < 6; i++) f[i] = wl_fixed_from_double(v[i]);
    archipel_glass_v1_shape(glass, l->surface, index, group, f[0], f[1], f[2], f[3], f[4], f[5]);
}

// The bar draws them, below this surface and together with its own
void lens_lend(struct lens *l, int lent) {
    if (l->on && surface_of(l) == l->surface && archipel_glass_v1_get_version(glass) >= 5) archipel_glass_v1_lend(glass, l->surface, lent);
}

// No glass from the next picture on
void lens_unset(struct lens *l) {
    if (l->on && surface_of(l) == l->surface) archipel_glass_v1_unset(glass, l->surface);
    l->on = 0;
}
