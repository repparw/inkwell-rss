/* Native Inkwell reader. A single in-flight worker owns all cache writes. */
#include "ui.h"
#include <signal.h>
#include <sys/stat.h>
#include <sys/wait.h>

#define APP "/usr/local/apps/rss"
#ifndef TEST_SCREEN
#define LOCAL "/mnt/us/inkwell-rss"
#define ACCOUNTS APP "/accounts"
#else
#define LOCAL "rss-sample"
#define ACCOUNTS "accounts"
#endif

#define ROW_H 160
#define ROW_Y 164
#define PER 7
#define SIDE 245
#define LIST_Y (cloud ? 502 : 396)
#define FEED_H 99
#define PAGE (cloud ? 8 : 9)
#define MAX_FEEDS 512
#define MAX_ROWS 60
typedef struct {
    char id[22], title[920], source[300], date[24], duration[40];
    int read;
} item;
typedef struct {
    char id[22], name[920], badge[40];
} feed;
static item items[MAX_ROWS];
static feed feeds[MAX_FEEDS], removing;
static int cloud, unread, drawer, confirming, top, count, nfeeds, offset;
static char names[7][165], folder[128];
static int accounts, images;
static const rect image_btn = {300, 1230, 700, 110};
static char shelf[42], heading[920], selected[22], note[128];
static const rect menu = {925, 14, 140, 120}, filter = {630, 19, 292, 110};
static const rect prev = {35, 1317, 216, 102}, next = {821, 1317, 216, 102},
                  status_btn = {330, 1322, 412, 94};
static const rect close_btn = {917, 12, 144, 125}, add_btn = {748, 149, 267, 96},
                  account_btn = {291, 149, 438, 96};
static const rect primary = {SIDE, 273, 827, 106}, secondary = {SIDE, 379, 827, 106};
static const rect up = {300, 1317, 213, 100}, down = {804, 1317, 220, 100};
static const rect cancel = {128, 837, 342, 104}, remove_btn = {520, 837, 425, 104};
static rect article(int n) { return (rect){MARGIN, ROW_Y + n * ROW_H, W - 2 * MARGIN, ROW_H - 2}; }
static rect feedrow(int n) { return (rect){SIDE, LIST_Y + n * FEED_H, W - SIDE, FEED_H}; }
static const char *home(void) { return cloud ? folder : LOCAL; }
static const char *worker(void) { return cloud ? APP "/miniflux.py" : APP "/rss.py"; }
static void cache_key(char *out, size_t n) {
    if (unread && !strcmp(shelf, "latest"))
        snprintf(out, n, "unread");
    else
        snprintf(out, n, "%s%s", shelf, unread && cloud ? "-unread" : "");
}
static void choose(const char *id, const char *name) {
    snprintf(shelf, sizeof shelf, "%s", id);
    snprintf(heading, sizeof heading, "%s", name);
    accounts = drawer = confirming = top = offset = 0;
    selected[0] = note[0] = 0;
}
static void read_accounts(void) {
    memset(names, 0, sizeof names);
    strcpy(names[0], "On this Kindle");
    for (int i = 1; i < 7; i++) {
        char path[160];
        snprintf(path, sizeof path, ACCOUNTS "/%d/label", i);
        FILE *f = fopen(path, "r");
        if (f) {
            if (fgets(names[i], sizeof names[i], f))
                names[i][strcspn(names[i], "\r\n")] = 0;
            fclose(f);
        }
    }
}
static void backend(int remote) {
    cloud = remote;
    if (cloud) {
        char slot[2] = {(char)('0' + cloud), 0};
        snprintf(folder, sizeof folder, LOCAL "/profiles/%s", slot);
        setenv("INK_ACCOUNT", slot, 1);
    } else
        unsetenv("INK_ACCOUNT");
    unread = 0;
    choose("latest", "All articles");
}
static FILE *table(const char *id) {
    char file[240];
    snprintf(file, sizeof file, "%s/%s.tsv", home(), id);
    return fopen(file, "r");
}
static int record(FILE *f, item *it) {
    char buf[1700];
    while (f && fgets(buf, sizeof buf, f)) {
        char *v[6] = {buf};
        int i;
        for (i = 1; i < 6; i++) {
            char *s = strchr(v[i - 1], '\t');
            if (!s)
                break;
            *s = 0;
            v[i] = s + 1;
        }
        if (i != 6 || !*v[0] || strlen(v[0]) > 20 || strspn(v[0], "0123456789") != strlen(v[0]))
            continue;
        v[5][strcspn(v[5], "\r\n")] = 0;
        strcpy(it->id, v[0]);
        it->read = !strcmp(v[1], "read");
        snprintf(it->duration, sizeof it->duration, "%s", v[2]);
        snprintf(it->date, sizeof it->date, "%s", v[3]);
        snprintf(it->source, sizeof it->source, "%s", v[4]);
        snprintf(it->title, sizeof it->title, "%s", v[5]);
        return 1;
    }
    return 0;
}
static void load_feeds(void) {
    FILE *f = table("feeds");
    item it;
    nfeeds = 0;
    while (nfeeds < MAX_FEEDS && record(f, &it)) {
        feed *entry = &feeds[nfeeds++];
        strcpy(entry->id, it.id);
        strcpy(entry->badge, it.duration);
        strcpy(entry->name, it.title);
    }
    if (f)
        fclose(f);
    if (offset >= nfeeds)
        offset = 0;
}
static void load(void) {
    char k[64];
    cache_key(k, sizeof k);
    FILE *f = table(k);
    if (!f && unread)
        f = table(shelf);
    count = 0;
    while (count < MAX_ROWS && record(f, &items[count])) {
        if (!unread || !items[count].read)
            count++;
    }
    if (f)
        fclose(f);
    if (top >= count)
        top = count ? (count - 1) / PER * PER : 0;
    load_feeds();
}
static int current(void) {
    for (int i = top; i < count && i < top + PER; i++)
        if (!strcmp(items[i].id, selected))
            return i;
    return -1;
}

static pid_t job;
static int adding, manual;
static char requested[64];
#ifndef TEST_SCREEN
static int finish(pid_t pid, int wait) {
    int st = 0;
    pid_t result;
    do {
        result = waitpid(pid, &st, wait ? 0 : WNOHANG);
    } while (result < 0 && errno == EINTR);
    if (!result)
        return -1;
    return result == pid && WIFEXITED(st) ? WEXITSTATUS(st) : 1;
}
static pid_t spawn(char *const args[]) {
    pid_t pid = fork();
    if (!pid) {
        execv(args[0], args);
        _exit(127);
    }
    return pid;
}
#endif
static void stop_job(void) {
#ifndef TEST_SCREEN
    if (job > 0) {
        kill(job, SIGTERM);
        finish(job, 1);
    }
#endif
    job = 0;
    adding = manual = 0;
}
static int local_change(char *op, char *id, char *value) {
    stop_job();
#ifndef TEST_SCREEN
    pid_t p = spawn((char *[]){"/usr/bin/python3", "-IB", (char *)worker(), op, id, value, NULL});
    return p < 0 ? 1 : finish(p, 1);
#else
    return 0;
#endif
}
static void start_job(const char *op, const char *arg, int explicit) {
    stop_job();
    note[0] = 0;
    manual = explicit;
    adding = !strcmp(op, "add");
    snprintf(requested, sizeof requested, "%s", op);
#ifndef TEST_SCREEN
    job = spawn(
        (char *[]){"/usr/bin/python3", "-IB", (char *)worker(), (char *)op, (char *)arg, NULL});
    if (job < 0) {
        adding = manual = 0;
        job = 0;
        strcpy(note, "Could not start the reader service.");
    }
#else
    job = 1;
#endif
}
static void refresh_list(int explicit) {
    char k[64];
    cache_key(k, sizeof k);
    if (!cloud && !nfeeds) {
        stop_job();
        return;
    }
    start_job("sync", cloud ? k : shelf, explicit);
}
static void reader_sleep(void) {
#ifndef TEST_SCREEN
    sleep_now();
#endif
    if (cloud && !drawer && !job) {
        refresh_list(0);
        /* Idle sleep can resume inside input_wait(-1). Return to the job loop. */
        evq_push((event){EV_NONE});
    }
}
static void open_scope(const char *id, const char *name) {
    choose(id, name);
    load();
    refresh_list(0);
}
static void complete(int rc) {
    job = 0;
    if (adding && (!rc || rc == 10)) {
        unread = 0;
        choose("latest", "All articles");
        load_feeds();
        char path[200], id[22];
        snprintf(path, sizeof path, "%s/added", home());
        FILE *f = rc ? NULL : fopen(path, "r");
        if (f) {
            if (fgets(id, sizeof id, f))
                for (int i = 0; i < nfeeds; i++)
                    if (!strcmp(id, feeds[i].id)) {
                        choose(id, feeds[i].name);
                        break;
                    }
            fclose(f);
        }
    }
    if (rc) {
        const char *msg = rc == 10  ? "Subscribed. Pull down to retry loading."
                          : rc == 3 ? "Check the Miniflux key."
                          : rc == 5 ? "Check the feed address or format."
                          : rc == 7 ? "Some feeds are offline."
                          : rc == 8 ? "The local feed limit is 24."
                          : rc == 9 ? "Add a feed from the menu."
                          : adding  ? "Could not reach that feed."
                                    : "Offline";
        snprintf(note, sizeof note, "%s", msg);
    } else if (manual && !adding)
        top = 0;
    adding = manual = 0;
    load();
}
static void start_reader(void) {
    images = access(LOCAL "/images", F_OK) == 0;
    read_accounts();
    int source = 0;
    FILE *f = fopen(LOCAL "/active", "r");
    if (f) {
        int i = fgetc(f) - '0';
        if (i >= 0 && i < 7 && names[i][0])
            source = i;
        fclose(f);
    }
    backend(source);
    load();
    refresh_list(0);
}

static void fit(font *face, int size, int x, int y, int width, const char *str, int ink) {
    char result[1050];
    text_fit(face, size, str, width, result, sizeof result);
    text(face, size, x, y, result, ink);
}
static void chevron(int x, int y, int direction, int ink) {
    line(x - direction * 10, y - 16, x + direction * 6, y, 4, ink);
    line(x - direction * 10, y + 16, x + direction * 6, y, 4, ink);
}
static void pager(rect a, rect b, int page, int pages) {
    if (pages <= 1)
        return;
    char label[48];
    snprintf(label, sizeof label, "%d   /   %d", page + 1, pages);
    if (page > 0) {
        chevron(a.x + 42, a.y + 51, -1, BLACK);
        text(&f_ui_bold, 31, a.x + 72, a.y + 30, "Previous", BLACK);
    }
    if (page + 1 < pages) {
        text_right(&f_ui_bold, 31, b.x + b.w - 72, b.y + 30, "Next", BLACK);
        chevron(b.x + b.w - 42, b.y + 51, 1, BLACK);
    }
    if (drawer || current() < 0)
        text_center(&f_ui, 30, drawer ? (W + SIDE) / 2 : W / 2, 1348, label, 0x44);
}
typedef struct {
    int y, n, read;
} lines;
static void headline(const char *s, int len, void *ctx) {
    lines *b = ctx;
    if (b->n >= 2)
        return;
    char buf[1050];
    snprintf(buf, sizeof buf, "%.*s%s", len, s, b->n == 1 && s[len] ? "..." : "");
    fit(b->read ? &f_ui : &f_ui_bold, 41, MARGIN + 40, b->y + 46 * b->n++, W - 2 * MARGIN - 42, buf,
        b->read ? 0x42 : BLACK);
}
static void draw_list(void) {
    fill(0, 0, W, H, WHITE);
    chevron(67, 77, -1, BLACK);
    fit(&f_serif_bold, 69, 119, 32, 505, heading, BLACK);
    text(&f_ui_bold, 32, 665, 56, "Unread", BLACK);
    rrect_fill(804, 51, 95, 51, 25, BLACK);
    if (!unread)
        rrect_fill(807, 54, 89, 45, 22, WHITE);
    disc(unread ? 873 : 830, 76, 17, unread ? WHITE : BLACK);
    for (int i = 0; i < 3; i++)
        fill(955, 57 + i * 18, 58, 5, BLACK);
    fill(MARGIN, 145, W - 2 * MARGIN, 3, BLACK);
    for (int j = 0; j < PER && top + j < count; j++) {
        item *it = &items[top + j];
        int y = article(j).y;
        if (!it->read)
            disc(MARGIN + 10, y + 31, 9, BLACK);
        fit(&f_ui_bold, 29, MARGIN + 40, y + 13, 555, it->source, 0x38);
        char when[96];
        snprintf(when, sizeof when, "%s   ·   %s", it->date, it->duration);
        text_right(&f_ui, 28, W - MARGIN, y + 13, when, 0x44);
        lines b = {y + 55, 0, it->read};
        text_wrap(it->read ? &f_ui : &f_ui_bold, 41, it->title, W - 2 * MARGIN - 42, headline, &b);
        fill(MARGIN, y + ROW_H - 5, W - 2 * MARGIN, !strcmp(it->id, selected) ? 4 : 1,
             !strcmp(it->id, selected) ? BLACK : 0xa0);
    }
    if (!count) {
        const char *empty = adding              ? "Adding feed…"
                            : job               ? "Updating…"
                            : !cloud && !nfeeds ? "Add your first feed"
                            : unread            ? "No unread articles"
                                                : "No articles yet";
        text_center(&f_serif_bold, 65, W / 2, 602, empty, BLACK);
        if (!cloud && !nfeeds && !job)
            pill((rect){W / 2 - 172, 734, 344, 95}, "+ Add feed", 1);
    }
    pager(prev, next, top / PER, (count + PER - 1) / PER);
    int idx = current();
    if (idx >= 0)
        pill(status_btn, items[idx].read ? "Mark unread" : "Mark read", 1);
    if (*note || (job && manual && count)) {
        const char *s = *note ? note : adding ? "Adding feed…" : "Refreshing…";
        int w = text_width(&f_ui_bold, 28, s) + 48;
        rrect_fill((W - w) / 2, 1258, w, 58, 29, BLACK);
        text_center(&f_ui_bold, 28, W / 2, 1270, s, WHITE);
    }
}
static void entry(rect r, const char *name, const char *badge, int active, int manage) {
    if (active)
        rrect_fill(r.x + 27, r.y + 5, r.w - 54, r.h - 10, 12, BLACK);
    int ink = active ? WHITE : BLACK;
    fit(&f_ui_bold, 35, r.x + 59, r.y + 26, r.w - (manage ? 320 : 185), name, ink);
    if (badge && *badge)
        text_right(&f_ui, 26, W - (manage ? 155 : 68), r.y + 34, badge, ink);
    if (manage)
        for (int i = 0; i < 3; i++)
            disc(W - 108 + i * 17, r.y + r.h / 2, 4, ink);
}
static void draw_drawer(void) {
    for (int y = 0; y < H; y++)
        for (int x = 0; x < SIDE; x++)
            fb[y * PITCH + x] >>= 1;
    fill(SIDE, 0, W - SIDE, H, WHITE);
    fill(SIDE, 0, 3, H, BLACK);
    text(&f_serif_bold, 69, SIDE + 55, 32, accounts ? "Accounts" : "Feeds", BLACK);
    line(957, 54, 996, 93, 4, BLACK);
    line(996, 54, 957, 93, 4, BLACK);
    if (accounts) {
        int pos = 0;
        for (int i = 0; i < 7; i++)
            if (*names[i]) {
                entry((rect){SIDE, 152 + pos++ * 121, W - SIDE, 113}, names[i], NULL, cloud == i,
                      0);
            }
        entry((rect){SIDE, 152 + pos * 121, W - SIDE, 113}, "+ Add Miniflux account", NULL, 0, 0);
        fill(SIDE + 55, 1154, W - SIDE - 110, 2, BLACK);
        text(&f_ui, 29, SIDE + 58, 1183, "Loads pictures from publishers over HTTPS.", 0x40);
        pill(image_btn, images ? "Download images   ·   On" : "Download images   ·   Off", images);
        return;
    }
    fit(&f_ui_bold, 37, SIDE + 58, 171, 346, names[cloud], BLACK);
    line(674, 189, 689, 204, 4, BLACK);
    line(689, 204, 704, 189, 4, BLACK);
    pill(add_btn, "+ Add feed", 0);
    entry(primary, "All articles", NULL, !strcmp(shelf, "latest"), 0);
    if (cloud)
        entry(secondary, "Starred", NULL, !strcmp(shelf, "starred"), 0);
    fill(SIDE + 55, LIST_Y - 8, W - SIDE - 110, 2, BLACK);
    for (int i = 0; i < PAGE && i + offset < nfeeds; i++) {
        feed *f = feeds + offset + i;
        entry(feedrow(i), f->name, cloud ? NULL : f->badge, !strcmp(shelf, f->id), !cloud);
    }
    if (!nfeeds)
        text(&f_ui, 32, SIDE + 58, LIST_Y + 33,
             cloud ? (job ? "Loading feeds…" : "No feeds cached") : "No subscriptions yet", 0x48);
    pager(up, down, offset / PAGE, (nfeeds + PAGE - 1) / PAGE);
}
static void draw_confirm(void) {
    fill(0, 0, W, H, 0x68);
    rrect_fill(65, 443, W - 130, 566, 26, WHITE);
    text(&f_serif_bold, 70, 125, 493, "Unsubscribe?", BLACK);
    fit(&f_ui_bold, 41, 126, 619, W - 252, removing.name, BLACK);
    text(&f_ui, 34, 126, 700, "This removes the feed and its saved articles", BLACK);
    text(&f_ui, 34, 126, 749, "from this Kindle.", BLACK);
    pill(cancel, "Cancel", 0);
    pill(remove_btn, "Unsubscribe", 1);
}
static void draw(void) {
    if (confirming) {
        draw_confirm();
        return;
    }
    draw_list();
    if (drawer)
        draw_drawer();
}

static void add_feed(void) {
#ifndef TEST_SCREEN
    char url[256] = "https://";
    char title[180];
    snprintf(title, sizeof title, "Add to %.30s", names[cloud]);
    if (!text_entry(title, "RSS or Atom feed address", url, sizeof url, 0) || !url[0] ||
        !strcmp(url, "https://"))
        return;
    drawer = 0;
    start_job("add", url, 1);
#endif
}
static void add_account(void) {
#ifndef TEST_SCREEN
    char name[41] = "", base[240] = "https://", token[256] = "";
    if (!text_entry("Miniflux", "Account name", name, sizeof name, 0) || !*name ||
        !text_entry("Miniflux", "Server address", base, sizeof base, 0) || !*base ||
        !text_entry("API key", "Stored in plain text on this Kindle", token, sizeof token, 1) ||
        !*token)
        return;
    stop_job();
    toast("Checking account…");
    int fd[2], rc = 1;
    if (!pipe(fd)) {
        pid_t p = fork();
        if (!p) {
            close(fd[1]);
            if (dup2(fd[0], 0) < 0)
                _exit(127);
            close(fd[0]);
            execl("/usr/bin/python3", "python3", "-IB", APP "/miniflux.py", "signup", (char *)NULL);
            _exit(127);
        }
        close(fd[0]);
        if (p > 0)
            dprintf(fd[1], "%s\n%s\n%s\n", name, base, token);
        close(fd[1]);
        if (p > 0)
            rc = finish(p, 1);
    }
    explicit_bzero(token, sizeof token);
    if (rc) {
        drawer = accounts = 0;
        strcpy(note, rc == 3 ? "Check your API key." : "Could not add account.");
    } else
        read_accounts();
#endif
}
static void read_article(int i) {
    item *it = &items[i];
#ifndef TEST_SCREEN
    char path[256];
    snprintf(path, sizeof path, "%s/%s.epub", home(), it->id);
    pid_t pid =
        access(path, R_OK) ? -1 : spawn((char *[]){"/usr/local/bin/books", path, it->title, NULL});
    if (pid < 0 || finish(pid, 1)) {
        strcpy(note, "Could not open the saved article.");
        return;
    }
    input_drain();
#endif
    strcpy(selected, it->id);
}
static void switch_source(int remote) {
    accounts = 0;
    if (cloud == remote)
        return;
#ifndef TEST_SCREEN
    mkdir(LOCAL, 0700);
    FILE *f = fopen(LOCAL "/active", "w");
    if (f) {
        fputc('0' + remote, f);
        fclose(f);
    }
#endif
    stop_job();
    backend(remote);
    load();
    drawer = 1;
    refresh_list(0);
}
static void tap_drawer(int x, int y) {
    if (x < SIDE) {
        accounts = drawer = 0;
        return;
    }
    if (hit(close_btn, x, y)) {
        if (accounts)
            accounts = 0;
        else
            drawer = 0;
        return;
    }
    if (accounts) {
        if (hit(image_btn, x, y)) {
#ifndef TEST_SCREEN
            mkdir(LOCAL, 0700);
            if (images) {
                if (unlink(LOCAL "/images"))
                    return;
            } else {
                FILE *f = fopen(LOCAL "/images", "w");
                if (!f)
                    return;
                fclose(f);
            }
#endif
            images = !images;
            refresh_list(0);
            return;
        }
        int pos = 0;
        for (int i = 0; i < 7; i++)
            if (*names[i]) {
                if (hit((rect){SIDE, 152 + pos++ * 121, W - SIDE, 113}, x, y)) {
                    switch_source(i);
                    return;
                }
            }
        if (hit((rect){SIDE, 152 + pos * 121, W - SIDE, 113}, x, y))
            add_account();
        return;
    }
    if (hit(account_btn, x, y)) {
        accounts = 1;
        return;
    }
    if (hit(add_btn, x, y)) {
        add_feed();
        return;
    }
    if (hit(primary, x, y)) {
        open_scope("latest", "All articles");
        return;
    }
    if (cloud && hit(secondary, x, y)) {
        open_scope("starred", "Starred");
        return;
    }
    if (offset && hit(up, x, y)) {
        offset -= PAGE;
        return;
    }
    if (offset + PAGE < nfeeds && hit(down, x, y)) {
        offset += PAGE;
        return;
    }
    for (int i = 0; i < PAGE && offset + i < nfeeds; i++) {
        if (!hit(feedrow(i), x, y))
            continue;
        feed *f = &feeds[offset + i];
        if (!cloud && x >= W - 145) {
            removing = *f;
            confirming = 1;
        } else
            open_scope(f->id, f->name);
        return;
    }
}
static int tap(int x, int y) {
    *note = 0;
    if (confirming) {
        confirming = 0;
        if (hit(remove_btn, x, y)) {
            if (local_change("remove", removing.id, NULL)) {
                drawer = 0;
                strcpy(note, "Could not remove this feed.");
            } else if (!strcmp(shelf, removing.id)) {
                choose("latest", "All articles");
            }
            load();
        }
        return 1;
    }
    if (adding)
        return 1;
    if (drawer) {
        tap_drawer(x, y);
        return 1;
    }
    if (hit(back_btn, x, y))
        return 0;
    if (hit(menu, x, y)) {
        drawer = 1;
        offset = 0;
        if (cloud && !job)
            start_job("index", NULL, 0);
        return 1;
    }
    if (hit(filter, x, y)) {
        unread = !unread;
        top = 0;
        selected[0] = 0;
        load();
        if (cloud)
            refresh_list(0);
    } else if (!cloud && !nfeeds && !count && hit((rect){W / 2 - 172, 734, 344, 95}, x, y))
        add_feed();
    else if (top && hit(prev, x, y)) {
        top -= PER;
        selected[0] = 0;
    } else if (top + PER < count && hit(next, x, y)) {
        top += PER;
        selected[0] = 0;
    } else if (current() >= 0 && hit(status_btn, x, y)) {
        item *it = &items[current()];
        if (local_change("mark", it->id, it->read ? "unread" : "read"))
            strcpy(note, "Could not save status.");
        else {
            load();
            if (cloud)
                start_job("flush", NULL, 0);
        }
    } else
        for (int i = 0; i < PER && top + i < count; i++)
            if (hit(article(i), x, y)) {
                read_article(top + i);
                break;
            }
    return 1;
}
static int gesture(event e) {
    int dx = abs(e.ux - e.x), dy = e.uy - e.y;
    if (dy >= 135 && dy > dx * 2 && !confirming && !adding && !accounts) {
        if (drawer && cloud)
            start_job("index", NULL, 0);
        else
            refresh_list(1);
        return 1;
    }
    if (dx > 55 || abs(dy) > 55)
        return 1;
    return tap(e.x, e.y);
}
#ifndef TEST_SCREEN
int main(void) {
    if (fb_open() || fonts_load())
        return 1;
    input_open();
    signal(SIGPIPE, SIG_IGN);
    start_reader();
    int redraw = 1, touching = 0;
    for (;;) {
        if (redraw) {
            draw();
            flip();
            redraw = 0;
        }
        idle_hook = reader_sleep;
        event e = input_wait(job ? 250 : -1);
        idle_hook = sleep_now;
        if (e.type == EV_POWER) {
            touching = 0;
            reader_sleep();
            continue;
        }
        if (e.type == EV_DOWN)
            touching = 1;
        if (e.type == EV_TAP) {
            touching = 0;
            if (!gesture(e))
                break;
            redraw = 1;
        }
        if (job > 0 && !touching) {
            int result = finish(job, 0);
            if (result >= 0) {
                int index_needed = drawer && cloud && strcmp(requested, "index") != 0;
                complete(result);
                if (index_needed)
                    start_job("index", NULL, 0);
                redraw = 1;
            }
        }
    }
    stop_job();
    return 0;
}
#endif
