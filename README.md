# Inkwell RSS

Read RSS and Atom feeds offline on a Kindle Paperwhite 3 running [Inkwell](https://github.com/pragyaangaur/inkwell). Follow feeds directly or use up to six Miniflux accounts. The app turns articles into reflowable EPUBs and opens them in Inkwell Books, so the usual font controls, page turns, bookmarks and reading positions work.

![Article list, account selection and local feeds in the ARM simulator](screens.png)

## Reading

- Tap **Add feed** to subscribe on the Kindle. Use the menu at the upper right and tap **On this Kindle** to switch accounts or add a Miniflux server. Use its HTTPS base URL and a dedicated API key. Adding a feed with a server selected changes that account's subscriptions.
- The newest articles appear first. Tap **Unread** to filter, or pull down to refresh. The list refreshes on open and works from the cache while offline.
- Tap an article to open Books. Tap the top of a page for reading controls. Go back to the list and choose **Mark read** or **Mark unread**. Offline changes sync on the next successful refresh of that account.
- In **Accounts**, turn on **Download images** to include JPEG and PNG illustrations. This contacts external image hosts over HTTPS and reveals your IP address to them. It is off by default. Oversized, unsupported or unavailable images may be omitted.
- In the local feed list, tap **…** and **Unsubscribe** to remove the feed and its downloaded articles. This has no effect on Miniflux.

Local storage holds up to 24 subscriptions with 15 items each. The combined local list shows up to 60 items. Miniflux caches the 30 newest items per view. All articles and Unread also include up to 30 unread Read Later items. Only content supplied by the feed or server is available. For excerpts, enable full article fetching in Miniflux.

## Read Later with Miniflux

Queue a link while the Kindle is asleep. On the machine running triage, supply `MINIFLUX_URL` (the HTTPS base URL) and `MINIFLUX_API_KEY` for the same account you use in RSS. Keep the key in a secret store. The first enqueue creates a Read Later feed in Miniflux with polling disabled. Its `.invalid` address identifies the feed locally. No public feed or Kindle SSH access is required.

For a linked summary, save the following fields in `article.json`. Use your own words when reuse rights are unclear.

```json
{
  "url": "https://example.org/article",
  "title": "The original title",
  "author": "Original author",
  "source": "Publication",
  "summary": "What happened, why it matters and what remains uncertain."
}
```

For licensed material, replace `summary` with a `rights` attribution and a `blocks` array. Each block is a plain paragraph, a heading such as `{"heading":"Results"}`, or an image such as `{"image":"https://example.org/map.jpg","alt":"Predicted lava flow","credit":"Creator and license"}`. Check image permissions separately. Images use the reader’s **Download images** setting.

Run `python3 read_later.py article.json` once per selection. It prints the Miniflux entry ID. Sending a URL again keeps the original article and read state. Matching ignores fragments and common tracking parameters.

Open RSS with that Miniflux account selected. The active list syncs on open, on wake and when you pull down. If Wi-Fi is unavailable, the saved article stays in Miniflux until the next successful sync. Choose **Read Later** from the feed menu to browse the queue. Miniflux retention settings apply.

## Installation and privacy

This app targets the **common** edition on Paperwhite 3 with Settings → Apps. The community catalog is reviewed separately. Until accepted, the release files alone do not make it appear in the default catalog.

Like other Inkwell apps it runs as root. The program and its workers live in `/usr/local/apps/rss`. The drive folder `/mnt/us/inkwell-rss` holds subscriptions, article text, optional images and pending status changes. Books keeps reading positions in its own store. Miniflux API keys are plain text in root-only profile directories under `/usr/local/apps/rss/accounts`. Anyone with root or access to the underlying disk image can read them.

Removing the app keeps user data. To retire an account, revoke its key in Miniflux. To erase all reader data, remove both folders above after uninstalling. This discards pending changes and local subscriptions.

## Build and test

Use Bash, Zig 0.16.0, Python 3.11 or later and GNU coreutils. The UI tests also use qemu-arm and sed. Run these commands from the repository root.

```sh
git clone https://github.com/pragyaangaur/inkwell.git build/inkwell
git -C build/inkwell checkout 0fb1ce6ad42fd748804c5a8f808b708805bb24b7
./build.sh build/inkwell
./test.sh build/inkwell
```

The ARM executable uses the unmodified Inkwell UI headers and stb_truetype. The tests use synthetic feeds and a simulated 1072 × 1448 framebuffer. They exercise both subscription modes, offline reads, read-state retries, image handling and touch navigation. The release relies on Inkwell's installed Python 3, curl, fonts and Books. See [LICENSE](LICENSE) for MIT notices.
