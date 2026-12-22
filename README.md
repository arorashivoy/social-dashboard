# Social dashboard ("Cutting Room")

A dashboard on the Raspberry Pi that publishes a clip as an Instagram Reel and a YouTube Short, and shows the analytics.

- **Address:** `https://social.arorashivoy.win` (Cloudflare Access, email code), `http://100.75.113.105:8097` (Tailscale)
  or `http://192.168.0.200:8097` (home network).
- **Clip folder:** `/mnt/storage/social-clips/inbox`. After a full upload, the clip moves to `posted/`.
- **Service:** `systemctl --user restart social-dashboard` (unit in `~/.config/systemd/user`).
  The template of the unit is `systemd/social-dashboard.service`. Copy it and put the AUD tag in it.
- **Secrets and state:** `data/config.json` and `data/state.json` (mode 600). Do not commit `data/`.

## How it works

1. Copy a vertical MP4 or MOV clip to the inbox.
2. Write one line about the clip and select **Suggest 3 captions**. The server runs `claude -p` on 4 frames
   of the clip. The tools `humanize.py` and `caption.py` of the `ig-caption` and `ig-human` skills clean and lint the text.
3. Select one option (or write your own), edit it, and select **Upload**.

- **YouTube:** resumable upload with the YouTube Data API v3. Stats come from the Data API and the Analytics API.
- **Instagram:** Instagram API with Instagram login (`graph.instagram.com`). This API reads the video from a public
  address. During the upload the server opens a Cloudflare quick tunnel to port 8098. That port serves only the one
  clip, under a random token. The tunnel closes when the Reel is published.
  The server always uses this public link. The direct upload to `rupload.facebook.com` always failed, so it is removed.

The steps for the Instagram token and the YouTube client are on the **Setup** tab.

### Cover images

The clipping tool can put a cover next to a short: `X.jpg` for `X.mp4`, in the same folder (JPEG, 1080x1920).
The pairing by file name is the rule. The block `thumbnail` in the MP4 record is only extra information.

- **Preview:** the inbox and the Uploaded tab show the cover. If there is no cover, they show a frame of the clip.
- **Instagram:** the server sends the cover as `cover_url` in the REELS container. The tunnel serves the cover at
  `/v/<token>/cover.jpg`, with the same token as the clip.
- **YouTube:** after the upload, the server tries `thumbnails.set`. If YouTube refuses it (for example, the channel
  is not verified), the job shows a warning and the upload stays complete.
- **Files:** the cover moves to `posted/` with the clip, and a delete removes the cover too. A `.jpg` alone is
  never a clip.

## Access rules

The server has no login of its own. It accepts two types of request:

- **Local:** loopback, private LAN and Tailscale addresses, with an IP address or the Pi hostname as the host.
- **Public hostname:** `social.arorashivoy.win` goes through the shared tunnel `rpi-dashboard`
  (`~/.cloudflared/rpi-dashboard.yml`). The Access application "Social Dashboard" permits only Shivoy's email.
  The server also checks the signature and the audience of the header `Cf-Access-Jwt-Assertion`. If the Access
  application is removed, the public hostname gives 403.

The values `SOCIAL_PUBLIC_HOST`, `CF_ACCESS_TEAM` and `CF_ACCESS_AUD` are in the systemd unit. If you make the
Access application again, put the new AUD tag in the unit.

## Scheduling (reels)

The clip card has **Schedule** (add the clip to the queue) and **Post now** (the old direct upload).
The **Schedule** tab has one button, **Schedule N ready clips**, and **Preview the spread**. **No time is picked anywhere.**
Pressing Schedule only adds clips to the queue. A clip is ready when it has all 3 caption drafts and is not being prepared.
The press is your approval. There is no second click. The dashboard then spreads the whole queue by itself:

- **One week:** `slot_grid()` spreads the whole queue over 7 days. On each day it takes `ceil(reels left / days left)` slots, at most
  `max_per_day` (3). So 5 reels are 1 a day, 12 reels are 2 a day, 21 reels are 3 a day. If the queue is more than 7 x 3 = 21 reels,
  every day has 3 posts and the queue runs past the week (22 reels end on day 8). The Schedule tab shows this in the rule text.
- **Which times:** the **best times of the skill `ig-plan`**, not fixed times in the code. The dashboard reads the fenced block
  `best-times` in `~/.claude/skills/ig-plan/SKILL.md` each time it plans. Today it holds `slots: 19:30, 12:00, 09:00`,
  `max_per_day: 3`, `min_gap_minutes: 180` (IST; the Reels times of the skill `social`: 9 AM, 12 PM, 7-9 PM; 3 to 4 hours apart for
  2 to 3 posts a day). With 1 post a day it uses 19:30, with 2 a day 12:00 and 19:30, with 3 all three. A listed slot closer than the
  gap to an earlier one is dropped. If the block is missing or not valid (or the time zone is not IST), the dashboard uses these same
  values and shows "default" as the source in the Schedule tab. To change the times, gap or limit, change the block in the skill.
- **New clips re-spread the queue:** each press adds the ready clips and spreads **all** entries that are not posted yet (new and
  already queued) again, oldest first, round-robin by source stream. An entry that moves keeps its approval (the hash is made again
  for the new time; the file and the captions must be the same as approved). If queued entries moved, one Telegram message on the
  reel bot lists the new times.
- **Not moved:** an entry that is due within 60 minutes or late (the outage recovery below handles it), one that is running or
  `needs_review`, and one whose file changed after the approval. They keep their time and block the gap around it.
- **Telegram on every press:** one message on the reel bot, "SCHEDULED N reels", lists each new clip with its slot (and, if old entries moved, the second message with the new times).
- **Clips tab:** a clip that is scheduled or running is hidden there. It shows in the Schedule tab. A `needs_review` clip stays in the Clips tab.
- **Preview the spread** shows the same list (new, moved, same) and saves nothing.
- A press can be one clip (the button of a card) or all ready clips (the tab). The queue is all or nothing: if a reminder line cannot
  be added, the lines already added are removed and nothing is saved.
Publishing then runs only from the reminder lines through `post-scheduled`, so it works when the dashboard is stopped.

- Queue: `data/state.json`, key `queue`. Statuses: scheduled, running, done, failed, cancelled, missed, needs_review.
- Time zone: IST. The job starts 10 minutes before the slot. A post that is up to 120 minutes late goes out at once.
  A post that is more than 120 minutes late is recovered (next section). Nothing is dropped as "missed" any more.
- Slots: see above (best times of the skill `ig-plan`, gap from the skill, 180 minutes). The 11:00-23:00 IST window is only for a late post that goes out at once (next section).
- Each entry has one `cmd:` line in `~/.config/reminders/reminders.txt` that runs `~/bin/post-scheduled <id>`.
  The script waits for DNS, starts the dashboard if it is off, and calls `POST /api/schedule/run` on loopback. It is safe to run twice.
- Approval hash: file, cover, captions, time and platforms. If one changes, the entry goes to needs_review and nothing posts.
- Instagram: 3 trial reels per clip (one per caption, `graduation_strategy` MANUAL). After the trial check delay (24 or 48 hours, a setting) the insights are scored
  and the winner goes to Telegram with a permalink. Open it and tap Share to everyone.
- YouTube: one upload with the first caption, private with `publishAt` set to the slot.
- A send that breaks half way or hits a rate limit becomes needs_review. The dashboard never resends it by itself.
- Telegram: all scheduling messages go to a separate bot. Files in `~/.config/social-dashboard/`:
  `sched-bot.token` (line 1) and `sched-bot.chat` (line 1). If they hold placeholders, the message goes to `data/sched-notify.log` only.
  After you message the bot, run `post-scheduled find-chat` to fill the chat id.
- The dashboard stays off at boot. The reminder timer starts it when a post is due (`post-scheduled` waits for DNS, then runs
  `systemctl --user start social-dashboard`; the user manager lingers, so this works after a boot without a login).

## The Pi was off at post time

`reminders.timer` runs `remind run` 30 seconds after the user manager starts (and `Persistent=true`), so every line that was due
while the Pi was off runs after boot, however old it is (a plain reminder of 5 days ago also fires; this is tested).
For a post line, `post-scheduled` starts the dashboard and calls `/api/schedule/run`. The dashboard also checks at its own start
and every 5 minutes. For each scheduled entry that is more than 120 minutes late (`sched_recover`), oldest first:

- **At once**, if now is inside the daily window (11:00-23:00 IST) and the last post is at least the gap ago.
  The last post counts every entry that was done, running, or interrupted after a send. At most one entry goes at once.
- **Otherwise it moves** to the next free slot of the best times of the skill `ig-plan` (spread over a week), at least 15 minutes ahead
  and at least the gap after the previous post.
- **Later posts shift** later when they would break the gap. A later post that already holds the gap keeps its slot.
  The order of the posts stays the same. The approval hash is made again for the new time, but only if the file and captions
  are the same as approved; if not, the entry becomes needs_review and nothing posts.
- **One Telegram message** on the reel bot lists what posted at once, what moved and the new times.
- Reminder lines follow the queue. `remind run` holds its lock while it runs `post-scheduled`, so the dashboard fixes the lines in a
  thread that waits for the lock (`sched_fix_lines`: one line for each scheduled entry at slot minus 10 minutes; lines of entries
  that are not scheduled are removed). An old line of a moved entry ends with exit 0 and does nothing.
- `post-scheduled` never gives up on a late post. If there is no network or the dashboard does not start (for example the storage card is
  not mounted yet), it exits 1 and `remind` tries again each minute.
- **Never resent:** an entry that was running, or broke after a send started, is needs_review. No sweep, recovery or reminder run
  sends it again, because that could post twice. Check Instagram and YouTube, then dismiss it.

## Reel pipeline (captions burned in, then drafts)

When the dashboard runs, it scans `inbox/` at the start and every 2 minutes. It handles each new clip, one at a time, in the background.
It never schedules, approves or posts. You press Schedule (card or tab) and the dashboard picks the slots.

1. **Burn in the captions** (`burnin.py`, the style of the approved GTA 6 samples). Bold word-by-word captions, the key word in
   yellow, the hook at the top (after the title card of the clip tool), and a green pop-up for a reward that has an amount
   (not for a goal or an unconfirmed counter). The text comes only from the timed lines of the clip record in the MP4 tags
   (`clipping.short/1` rev 2: `dialogue`, `onscreen_text`, `rewards`). Claude (Sonnet) chooses the phrases. The code checks every
   phrase (length, time, no overlap, no swear words). The result is `NAME_captioned.mp4` with its cover. The original and its cover
   move to `inbox/originals/` and stay unchanged. The new file has the same tags and one more field, `burned_captions`.
2. **Make 3 caption drafts** with the same step as the caption button on each card.

**Skipped:** a clip that already has caption drafts; a `_captioned` file; a clip with `burned_captions` or the feature
`subtitles` (the captions are already in the picture; only the drafts are made); a clip with no record or no timed text (the
captions are not burned; only the drafts are made). A file that changed in the last 45 seconds waits (the copy can be incomplete).

**Progress** shows on each card (waiting, burning with a percent bar, drafting). While a clip is prepared, Schedule, Post now,
Suggest and Delete are off for it. A failed clip shows the reason and **Try again**. The next clip goes on. The state is
`state.json`, key `pipeline` (queued, burning, drafting, done, failed, skipped). A done clip is not processed again.
The pipeline waits while an upload or a scheduled post runs. After a restart a running clip goes back to the queue.

To burn captions by hand: `python3 burnin.py SRC.mp4 PLAN.json DST.mp4` (the plan format is in the file).
Environment values for tests: `SOCIAL_PIPE_SCAN` (seconds, default 120), `SOCIAL_PIPE_STABLE` (seconds, default 45).

## Trial check delay

After a clip posts, the reel bot sends a Telegram message with the link of the best trial Reel. Share it to your profile
(Instagram: open the Reel, then Share to everyone). The delay is a setting in the Setup tab: **24 or 48 hours** (default 48,
because Instagram numbers can take up to 48 hours; at 24 hours some can be missing). A change applies to the next post. Each
queue entry keeps its own delay. It is the existing check (`post-scheduled <id> insights`). If no numbers come back, the
message lists the links of the trial Reels.
