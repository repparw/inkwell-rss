#undef NDEBUG
#define TEST_SCREEN
#include "reader.c"
#include <assert.h>

int main(void) {
    W = PITCH = 1072;
    H = 1448;
    fb = malloc(W * H);
    assert(fonts_load() == 0);
    start_reader();
    assert(cloud == 1 && job && !unread && count == 8 && !strcmp(shelf, "latest"));
    complete(0);
    reader_sleep();
    assert(job && !manual && !strcmp(requested, "sync") && evq_head != evq_tail);
    assert(input_wait(0).type == EV_NONE);
    complete(0);
    draw();
    printf("P5\n%d %d\n255\n", W, H);
    assert(fwrite(fb, 1, W * H, stdout) == W * H);
    assert(tap(910, 1355) && top == 7);
    assert(tap(121, 1355) && top == 0);
    assert(gesture((event){EV_TAP, 200, 205, 220, 455}) && manual && job && !*selected);
    complete(2);
    assert(count == 8 && !strcmp(note, "Offline"));
    assert(gesture((event){EV_TAP, 200, 205, 420, 215}) && !*selected);
    assert(tap(200, 205) && current() == 0);
    assert(tap(831, 71) && unread && count == 7 && current() < 0);
    assert(tap(830, 71) && !unread && count == 8);
    assert(tap(968, 80) && drawer);
    assert(tap(492, 190) && accounts);
    assert(tap(460, 441) && cloud == 2 && drawer && !accounts);
    assert(!strcmp(home(), LOCAL "/profiles/2") && !strcmp(getenv("INK_ACCOUNT"), "2"));
    assert(!strcmp(shelf, "latest"));
    assert(tap(540, 419) && !drawer && !strcmp(shelf, "starred"));
    assert(tap(968, 80) && tap(492, 190) && tap(460, 321));
    assert(cloud == 1 && !strcmp(getenv("INK_ACCOUNT"), "1") && drawer);
    assert(tap(444, 547) && !strcmp(shelf, "61") && !drawer);
    assert(tap(969, 77) && tap(420, 320) && !strcmp(shelf, "latest"));
    assert(!tap(69, 80));
    free(fb);
}
