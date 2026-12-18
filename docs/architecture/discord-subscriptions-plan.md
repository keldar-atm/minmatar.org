# Discord channel subscriptions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fleet schedules and pings, campaign timerboards and intel reach Discord through one router, with one edited message per channel, including corporation servers with a check on who can read them.

**Architecture:** Channels are registered for a purpose by an owner. Apps register providers with `discord.subscriptions`; the router matches items to registrations within the owner's clearance, computed when sending. Audience channels, tribe group channels and corporation follows keep their editors and are read as built-in destinations.

**Tech Stack:** Django, Celery (`AppTask`), Django Ninja, Astro + htmx, Rust components.

**Spec:** [issue #3556](https://github.com/minmatarfleet/minmatar.org/issues/3556). Letters A to I are its acceptance criteria. Where this plan's Decisions differ from the issue, this plan wins.

## Delivery

One pull request with every feature. It adds tables and writes the old columns as before, because [deploys.md](deploys.md) forbids dropping them while the old containers serve. A later cleanup, over two releases, removes the columns, `CampaignDiscordBoard`, the schedule channel setting, the shim tasks and their beat rows.

## Decisions (2026-12-18, @keldar-atm)

1. An allied fleet whose campaign audience is off the schedule stays off the alliance `#schedule`. A campaign with no audience still lists its allied fleets (#3576).
2. Timerboard and intel are campaign-only: coordination and ally owners. Alliance and corporations register schedule and pings. `intel_topics` is not built.
3. Gang and standing fleets keep their start pings (differs from B). Say so in the PR.
4. An ally link stops matching when `linked_by` is no longer a manager, Coordinator or IT role holder, or invited coordinator. A link with no `linked_by` keeps matching. Nothing is deleted; anyone who may link can take it over.
5. A corporation of type Alliance gets what the alliance gets; Associate gets only followed tribe groups' open fleets; any other gets nothing. Test state 9 moves the corporation to Associate (gets follows), then out (gets nothing).
6. A channel viewer qualifies only when `can_use_feature(user, "fleets.view_alliance")` is true. Do not use the website's `limited_to_own_groups`: it leaves pilots with no affiliation unlimited, and they must be flagged.

Also: allied fleets ping `#pings` only when the campaign setting picks an alliance audience. Draft campaigns post nothing to ally servers (today they do). `POST /start-now` stays silent on the audience channel.

## Global Constraints

- `fleets.tasks.update_fleet_schedule`, `campaigns.tasks.refresh_campaign_board(campaign_id, kind)` and `campaigns.tasks.refresh_campaign_boards` keep their names and arguments as shims.
- The package is discord/subscriptions/. `discord/router.py` is the Ninja API router and is not touched.
- `discord` never imports `fleets` or `campaigns`; they register providers in `AppConfig.ready()`.
- No Discord call in a web request except the existing channel list on save. Tests never reach Discord.
- Test files are flat (`backend/discord/tests.py` exists, so no `tests` package there).
- Copy is unchanged: `## Fleet Schedule` (` · <campaign>` only when every schedule registration on the channel is for that campaign), `- No upcoming fleets, go touch grass you nerd`, buttons `View Fleet Board` and `New Player Instructions`, 2000 characters with `…and N more`.
- Payload precedence on a shared channel: alliance > coordination > corporation > ally.
- Endpoints: one file each, typed schemas, `require_feature`, never `is_superuser`.

## Review Focus

1. First refresh of `#schedule` with messages people wrote: only the bot's are deleted (Task 4).
2. Two refreshes of one board at once: one message (Task 4).
3. A channel deleted or unreadable: others still update, the error is stored (Task 4).
4. ESI start fires the audience and campaign pings: one per channel (Task 6).
5. The feature wired to no affiliation: every viewer would be flagged; flag nobody and record an error (Task 8).

---

### Task 1: Models and data copy

**Files:** Modify `backend/discord/models.py`; schema and data migrations; create backend/campaigns/services/discord_mirror.py; tests backend/discord/test_subscription_migration.py (`@tag("migration")`), backend/campaigns/tests/test_discord_mirror.py.

**Produces:**
- `DiscordChannelSubscription(channel, purpose, owner, corporation null, campaign null, campaign_link null, tribe_group null, own_fleets_only, registered_by, created_at, last_posted_at, last_error, paused_at, paused_reason)`. `purpose`: `schedule | fleet_pings | timerboard | intel`. `owner`: `alliance | corporation | campaign_coordination | campaign_ally`. Foreign keys to other apps by string.
- `pause_on_exposure` (bool, default off) on the registration, the corporation's opt-in pause.
- `DiscordBoard(channel_id, purpose, message_id, content_hash, claimed_at)`, unique `(channel_id, purpose)`.
- `DiscordFleetPing(fleet_id, channel_id)`, unique together.
- `DiscordChannelExposure(subscription, discord_id, reason, flagged_at, notified_at, resolved_at, resolved_notified_at)`.
- `mirror_campaign(campaign)`: updates rows in place from the columns and links, so `last_error` survives. Creates missing guild and channel rows without calling Discord.

- [ ] Tests (H): each non-empty column becomes one registration; clearing removes it; running twice changes nothing; boards keep `message_id`; two boards on one channel merge; unset schedule setting creates nothing.
- [ ] Fail, implement, pass, commit.

The alliance `schedule` row is seeded once from the setting and then managed in the admin. Uniqueness with NULL foreign keys needs `get_or_create` and a model `clean()`.

### Task 2: Router and clearance

**Files:** backend/discord/subscriptions/registry.py and router.py; backend/fleets/subscription_provider.py, backend/campaigns/subscription_provider.py; both `apps.py`; test backend/discord/test_subscription_router.py.

**Produces:** `register_provider(kind, provider)`; `items_for(channel_id, purpose) -> list[Item]` where `Item(key, subscription)` carries the highest-precedence match; provider `matches(subscription, item) -> bool`.

- [ ] Tests: one per cell of table A, all five owner columns, as amended by Decisions 1 and 3 (schedules still exclude gang and standing); C filters only narrow; D: corporation changes type, coordinator scope removed, linker loses access, campaign becomes undisclosed.
- [ ] Fail, implement (reuse `on_schedule_without_audience`, `disclosure.coordinator_may`, `scheduled_fleets`), pass, commit.

### Task 3: Rendering

**Files:** backend/discord/subscriptions/render.py; move line and grouping code from `backend/fleets/tasks.py` and `backend/campaigns/services/discord_posts.py` into the providers; test backend/discord/test_subscription_boards.py.

**Produces:** `render(channel_id, purpose) -> dict | None`.

- [ ] Tests (E): grouping and order, `No Location` last, `### Tribe fleets` and footer, "forming now", clipping, custom emoji only on `DISCORD_GUILD_ID`, relayed View Fleet Board opens the campaign Fleets tab, header naming.
- [ ] Fail, implement, pass, commit.

### Task 4: Boards

**Files:** backend/discord/subscriptions/boards.py; `backend/discord/tasks.py`, `backend/discord/client.py` (`get_bot_user()`), `backend/app/queues.py`.

**Produces:** `queue_boards(purposes)`; tasks `refresh_board(channel_id, purpose)` (in `FAST_TASKS`) and `refresh_all_boards()`.

Follow the Stored Discord message row in [patterns.md](patterns.md): claim under a row lock, call Discord outside it; a refresh that finds the row claimed queues itself again.

- [ ] Tests: unchanged makes no call; change edits; 404 posts once; adoption deletes only the bot's messages; concurrent claim posts one; 403 sets `last_error`, others still update; last registration removed deletes message and row; finished campaign boards are left.
- [ ] Fail, implement, pass, commit.

### Task 5: Triggers and shims

**Files:** `backend/fleets/signals.py`, `backend/fleets/tasks.py`, `backend/campaigns/signals.py`, `backend/campaigns/tasks.py`, `backend/app/settings_celery.py`, existing tests.

Triggers queue every board of the affected purpose; the content hash drops unchanged ones. The 15-minute beat runs `refresh_all_boards`, which first mirrors unfinished campaigns.

- [ ] Tests: a fleet changing campaign, audience or status updates the board it left and joined; corporation type change refreshes; each shim queues the new task.
- [ ] Fail, implement, pass, commit.

### Task 6: Pings and intel

**Files:** backend/discord/subscriptions/pings.py; `backend/fleets/models.py`, `backend/tribes/helpers/fleet_post_destinations.py`, `backend/campaigns/services/discord_posts.py`, `backend/fleets/endpoints/catalog/post_ping_preview.py`; test backend/discord/test_subscription_pings.py.

**Produces:** `claim_ping(fleet_id, channel_id) -> bool`.

`start()` calls `notify_discord()` before `activate()`, so the alliance ping claims a shared channel first.

- [ ] Tests (B): one ping per channel; re-save and restart ping nothing; gang and standing still ping; private and cancelled never; start-now silent on the audience; corporation copy has `@here`, no custom emoji; intel respects scopes; the preview lists the router's channels and warns when none.
- [ ] Fail, implement, pass, commit.

### Task 7: Channel permissions and registering

**Files:** backend/discord/subscriptions/permissions.py; new endpoints under `backend/eveonline/endpoints/corporations/`; `backend/campaigns/endpoints/put_coordination.py`, `patch_discord_link.py`, `delete_discord_link.py`, `get_discord_links.py`, `discord_link_helpers.py`, `schemas.py`; `backend/discord/admin.py`.

**Produces:** `channel_permissions(member, roles, channel, guild_id, owner_id) -> int`: server owner and Administrator see everything; then @everyone and role base permissions; then channel overwrites for @everyone, roles (allow beats deny) and the member.

- [ ] Tests (F): each owner's allowed and refused users (403); a channel the bot can't see or post in is refused; a repeat registration updates; a link can be taken over when its linker lost access; admin registers only alliance-server channels; permission order, one test per step.
- [ ] Fail, implement, pass, commit. Check first that the live role read returns permission bits.

### Task 8: Exposure check

**Files:** backend/discord/channel_exposure.py; `backend/discord/tasks.py`; a type in `backend/notifications/types/`; test backend/discord/test_channel_exposure.py.

Its own loop inside `enforce_guild_member_policy`, over corporation guilds with an alliance-clearance registration. The existing pass only visits servers with a member policy. Reuse `read_server`, not `find_unwelcome` (exemptions don't count).

- [ ] Tests (G): unlinked and unaffiliated viewers flagged, on-leave Alliance not, bots not; one DM per channel per run with new people only; resolve; pause off by default and honoured when on; a failed read changes nothing.
- [ ] Fail, implement, pass, commit.

### Task 9: Screens

**Files:** `frontend/app/src/pages/partials/campaign_discord_component.astro`, `campaign_settings_component.astro`, `corporation_discord_component.astro`, `frontend/app/src/i18n/ui.ts`, API types.

Existing Rust components only. Campaign tab: who registered, purposes, last post, problems, why a link stopped, alliance server read-only. Corporation settings: schedule and pings pickers, "Only fleets our members run", pause switch, exposure warning.

- [ ] Tests: e2e for both screens at 390px and desktop, including a user who may not edit.
- [ ] Fail, implement, pass, commit.

### Task 10: Docs and checks

Update `docs/campaigns/ally-fleets.md`, `docs/tribes/group-fleet-roundup.md`, `backend/campaigns/README.md`, [external-limits.md](external-limits.md), [patterns.md](patterns.md); run the four reviews; walk the issue's 15 test states.

## Architecture

Review of this plan, run inline by its author.

- **Patterns reused:** `AppTask`, fast lane, Stored Discord message, Discord outbox, Notifications, expand then contract, pilot features, htmx, Rust components.
- **New pattern:** channel registrations with owner clearance and app-registered providers. Justified by @bearthatcares (#3556): "Fleets, campaign timers and intel reach Discord through five separate paths, and each one decides channels its own way" and "**One router** sends each event to the channels whose registration matches it, limited to what that channel's server is allowed to see." (@keldar-atm pointed to the issue as the justification, 2026-12-18.)
- **Scale:** one queued refresh per board per change. **Open:** production counts of links, boards, corporation servers and their members were not read.
- **Limits:** no ESI. Discord: one edit per changed board; the exposure check adds one channel read per registered channel and one member list per server, hourly.
- **Deploy:** new tables only; old task names kept.
