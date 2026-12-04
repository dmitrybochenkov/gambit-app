# Telegram Bot Flows

This document summarizes current user-visible workflows. Application services,
not handlers or keyboards, remain authoritative for permissions and business
rules.

## Registration And Access

A new Telegram user submits a display name and confirms a registration request.
SUPERADMIN reviews pending requests and may link the request to an existing
historical user or approve it as a new user. Approve/reject is an atomic claim:
only one concurrent decision wins. Applicant and other-superadmin notifications
are sent after commit and are best effort.

ACTIVE users receive role-appropriate menus. BLOCKED or unknown users cannot
reach protected use cases even through stale callbacks.

## Player Workflows

### Schedule And Registration

Players can view the current schedule and tournament details, register for
eligible tournaments, and cancel their own registrations. Availability follows
the current business week and the tournament's `registration_open` state.
Stale callbacks are revalidated by the service.

### Ratings, Profile, And History

Players can view regular and knockout ratings for supported scopes, their
profile and tournament history, Hall of Fame, and active rewards. Achievement
metadata comes from the database; Telegram may render a configured custom emoji
with a standard Unicode fallback.

### Rewards

An active prize-stack reward can be selected during check-in. Eligibility is
validated before result creation, and redemption and check-in commit atomically.
A used, cancelled, expired, or otherwise ineligible reward cannot be applied.

## ADMIN Workflows

### Check-In

ADMIN sees the ACTIVE tournament on the current business day. SUPERADMIN may
also select earlier ACTIVE tournaments. The root screen separates:

- registered players;
- players who played previously;
- a new player.

Registered candidates are tournament registrations minus existing tournament
results. Search and pagination use the same service-side eligibility rule.
Check-in creates one `TournamentResult`; it does not delete the registration.
Unknown gender is completed before reward choice and final check-in.

### Participants And Results

ADMIN can add eligible participants, remove an erroneous ACTIVE-tournament
check-in, and edit result fields supported by the bound variant. The result
screen exposes only capabilities the variant allows, including KO, Boss KO, and
bonus points.

Only checked-in players require final places. A tournament can therefore close
with three participants even if five players registered or the variant defines
five prize-place rules. Missing registered players receive no result, points,
statistics, or rewards.

### Close

The close flow is:

1. complete required result data and tournament fund;
2. preview the calculated outcome;
3. confirm close;
4. atomically persist points, status, and configured rewards;
5. show a short success control message;
6. publish separately when requested.

Close does not implicitly publish. Player notifications are post-commit and
best effort.

## SUPERADMIN Workflows

### Calendar And Planning

The calendar supports past and future months, cross-month weeks, tournament
details, manual creation, editable week autofill, approval, type change, and
eligible future deletion. Calendar creation selects a non-legacy immutable
variant. One tournament per date is enforced in the service and database.

Week templates store variant choices by weekday. Autofill previews before
mutation. Approval opens registration for unapproved tournaments but does not
publish the schedule.

### Tournament Constructor

The constructor lists mutable tournament families and their immutable variants.
SUPERADMIN can:

- create and edit family metadata;
- compare complete variant configurations;
- copy a variant into an FSM draft;
- edit economy, capabilities, prize rules, and prize-stack reward rules;
- save a changed, fingerprint-unique immutable variant.

A family with no variants can create its first variant by copying a non-legacy
variant from another family. No database variant is created until confirmation.
Constructor drafts are ephemeral and stale callback data is revalidated.

### CLOSED Correction

CLOSED correction uses a staged draft:

1. load a canonical snapshot;
2. edit proposed persisted fields;
3. preview points, rewards, combinations/photos, and recipient changes;
4. confirm atomic apply.

Bonus points use manual non-negative integer input rather than a fixed button
set. Unsupported fields, duplicate players, invalid place collections, stale
drafts, and `legacy_unknown` recalculation fail closed. Reward reconciliation
happens in the correction transaction; notifications are sent after commit.

### Other Management

SUPERADMIN can manage seasons, administrators, users, registration review,
Hall of Fame occurrences and photos, tournament formats, publications, and
future planning. Hall of Fame deletion addresses an occurrence by ID so repeated
achievements remain independent.

## Navigation Rules

Back returns to the owning screen and preserves only the state required by that
flow. Cancel clears the active draft and removes obsolete input keyboards.
Callbacks carry record IDs or explicit context, but every mutation reloads and
validates authoritative state. A callback label or hidden button is never an
authorization boundary.
