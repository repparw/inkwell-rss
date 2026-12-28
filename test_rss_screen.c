#undef NDEBUG
#define TEST_SCREEN
#include "reader.c"
#include <assert.h>
static void capture(const char *name) {
    draw();
    FILE *out = fopen(name, "wb");
    assert(out);
    fprintf(out, "P5\n%d %d\n255\n", W, H);
    assert(fwrite(fb, 1, W * H, out) == W * H);
    fclose(out);
}
int main(void) {
    W = PITCH = 1072;
    H = 1448;
    fb = malloc(W * H);
    assert(fonts_load() == 0);
    start_reader();
    complete(0);
    assert(tap(985, 78) && drawer);
    capture("rss-cloud.pgm");
    assert(tap(477, 191) && accounts);
    capture("rss-accounts.pgm");
    assert(tap(720, 1280) && images);
    assert(tap(720, 1280) && !images);
    assert(tap(477, 200) && !cloud && !accounts && drawer);
    assert(nfeeds == 2 && count == 7);
    capture("rss-feeds.pgm");
    assert(tap(128, 620) && !drawer);
    capture("rss-latest.pgm");
    assert(tap(815, 82) && unread && count == 6);
    assert(tap(815, 82) && !unread && count == 7);
    assert(tap(970, 60) && drawer);
    assert(tap(514, 441) && !drawer && count == 4);
    capture("rss-channel.pgm");
    assert(tap(815, 82) && unread && count == 3);
    assert(tap(970, 60) && drawer);
    assert(gesture((event){EV_TAP, 987, 441, 986, 930}) && !confirming);
    assert(tap(987, 441) && confirming && !strcmp(removing.name, "Field Notes"));
    capture("rss-confirm.pgm");
    assert(tap(221, 886) && !confirming && drawer && nfeeds == 2);
    assert(tap(970, 60) && !drawer);
    assert(!tap(69, 80));
    count = nfeeds = 0;
    refresh_list(0);
    assert(!job);
    capture("rss-empty.pgm");
    free(fb);
    puts("Source selection, navigation, filtering, swipe and unsubscribe passed");
}
