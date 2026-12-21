# Heinrich Fashion | Remaining Development and Render Deployment

## Decision

Deploy the current catalogue and inventory build as **password-protected staging on Render**. This verifies real HTTPS hosting. Public order-taking follows completion of the shopping workflow and release checks.

The ZIP snapshots passed React build and lint, 29 standard backend tests, all seven PostgreSQL migrations, and a separate same-SKU test with 10 reservations from 24 competing attempts for 10 units. Browser checks verified Owner TOTP and product publication, storefront visibility, and a limited Manager stock adjustment. These results establish the local foundation. They do not cover live shopping or hosted scale.

The Render staging bundle uses a single Docker web service and a private Render PostgreSQL database in Frankfurt. FastAPI serves the compiled React site and the existing API on the same origin. The database, staff accounts and secrets are separate from Windows development. The bundle uses Render's free plans for a short demonstration. Render's free database expires after 30 days, has no backups, and the web service can sleep or restart. Review the plan selection before provisioning. Use a paid database or another managed persistent tier for ongoing staging and production.

## Feature backlog

P0 protects the integrity of the first shopping workflow. P1 completes the remaining first-release functions. P2 establishes operational and launch evidence. The work below builds on the current repository.

| Priority and scope | Work remaining | Acceptance evidence |
| --- | --- | --- |
| P0 · SF-01–SF-06 public storefront | Restore live banners, published reviews, contact and newsletter calls. Connect product-detail, category, collection and search to targeted API reads with server-side paging, filtering and sorting. Use resolvable public media, localized names and descriptions, explicit empty/failure/404 states and honest stock status. In API mode, stop substituting fixtures after a failed request. | A true empty catalogue stays empty. A failed read offers retry. Direct product links load correctly, and missing records show 404. Search, banners, reviews, media and consent have observed requests and responses. |
| P0 · SF-07–SF-10 shopping foundation | Connect guest bag mutations to scoped cart APIs with the exact variant. Use backend pricing, promotions, checkout snapshots, inventory validation, pickup and zone-based delivery. Disable simulated checkout in the hosted build until a real submission contract is available. | Bag prices are server-confirmed. An unavailable variant and unresolved delivery fee prevent submission. Editing price-sensitive inputs invalidates the old checkout. |
| P0 · SF-09, SF-10, SF-14 + AD-09–AD-11 first real purchase | Implement persisted guest Cash on Delivery submission and tracking for one confirmed fulfilment method. Connect staff order acceptance, reservation, fulfilment and actual cash collection. Confirm the stock consumption checkpoint and whether handover can complete with cash due. | A synthetic order survives reload, appears in owned guest tracking and staff UI, reserves only available stock, and records cash separately. Retrying submission creates one order. |
| P1 · SF-11–SF-15 customer identity and **Favourites** | Implement registration, email verification, login/logout, recovery, account profile, addresses and order history. Add heart toggles to product cards and details, link the Wishlist, replace demo storage with owned list/add/remove calls. Extend the current product-only backend contract for optional variant identity if approved. | A customer saves and removes a favourite from both views. Saved products and selected variants survive a fresh session. Two accounts never share wishlists. A guest gets the appropriate sign-in prompt. Verification and recovery reach a test inbox. |
| P1 · SF-08–SF-10, SF-14 + AD-09–AD-12 commerce completion | Add staff offer and expiry for manual delivery quotes. Finish delivery assignment, dispatch, failed attempts, pickup and completion. Accept private Mobile Money evidence and implement manual verification, duplicate reference handling and paid-but-out-of-stock reconciliation. Implement return, exchange, restock and separately recorded refund approval/completion. | Customer and admin show consistent order, payment and fulfilment states. No order enters payment before an accepted quote. Concurrent and repeated financial actions respect stock and refund limits. |
| P1 · SF-16–SF-18 customer support and policy | Connect product requests, replies and private attachments. Publish About, FAQ, contact and approved delivery, return, privacy and terms content in both languages. Complete recovery states, accessible navigation and account error states. | A scoped customer can submit and track a request, and the correct published policy appears with permission-safe files and history. |
| P1 · AD-02–AD-08 catalogue and stock | Complete product and multi-variant editing, taxonomy and collection management, media upload and publication, banner scheduling, and usable inventory history. Preserve existing stock and existing publication references. | Staff can create a multi-variant product, upload media, publish, adjust stock and see the public change. Private assets remain scoped. |
| P1 · AD-13–AD-16 customers and marketing | Finish customer lookup and owned order links, verified-purchase reviews and moderation, product request attachments/replies/spam, promotion schedules, storefront placements and newsletter consent/unsubscribe. | A staff change reaches the correct customer or public projection, and consent withdrawal takes effect in the delivery selection. |
| P1 · AD-01 and AD-17–AD-21 administration | Complete usable dashboard, nine report categories, date filtering, export progress/download/expiry, costs and expenses, staff invitations, password reset, deactivation/grants, audit and typed settings. Finish Owner/Manager permission and two-factor cases. | Real browser actions persist. Role-scoped reports and exports exclude unauthorized records. Report totals reconcile against approved accounting definitions. |
| P1 · Notifications and media | Implement a worker for transactional email through a managed HTTPS email API. Use real provider credentials only at runtime. Keep local tests on a mail sink. Add durable public product assets and private evidence/report storage. | Verification, recovery and order emails are received in an approved inbox without duplicate delivery on retry. Report and evidence links preserve ownership and expiry. Files survive service restarts. |
| P2 · Build, deployment and operations | Set up private source control, reproducible builds, CI checks, staging HTTPS, isolated DB, migration and restore rehearsals, support runbook, and error and worker monitoring. Upgrade beyond the free demo before relying on retained data. | The staged build is reproducible and a backup can be restored. Document deploy revision, configuration, rollback limits and responsible staff. |
| P2 · Release and scale verification | Exercise HF-E01–HF-E03 using the current acceptance plan. Run HF-L01–HF-L05 only with the agreed workload in authorised staging. Measure edge caching, API/DB limits, lock waits, duplicate outcomes, errors and recovery before estimating capacity. | Storefront-to-admin order flow, report download and role changes pass browser tests. Capacity statements cite measured environments, throughput and limitations. |

## Suggested implementation order

1. **In parallel**, deploy private staging and fix P0 storefront regressions. Preserve browser-tested staff sign-in, catalogue and stock.
2. Deliver the single guest Cash on Delivery flow with backend cart, one approved fulfilment method, order tracking and the corresponding admin actions.
3. Finish customer identity and Favourites, then fulfilment variants, Mobile Money, returns and staff lifecycle. Confirm payment/stock exceptions, guest verification, approval rules, promotion combination and accounting policy before enabling affected workflows.
4. Complete supporting storefront/admin features, durable object storage, email and report processing.
5. Run hosted browser acceptance with synthetic data, verify backups and recovery, and only then decide which features the public release exposes.

## Render staging setup

The companion ZIP contains source-only copies of both apps, a Dockerfile, a Render Blueprint, startup scripts and a deployment README. It excludes the original environment file, database copies, node_modules, venv, built output and design-gallery PDFs.

The Blueprint creates one staging web service and one private staging database. FastAPI serves the Vite build and responds to /api/v1 on the same HTTPS origin. The staging access prompt is separate from staff login. Staging credentials are supplied as Render runtime variables. The launcher converts Render's internal PostgreSQL URL to the project's Psycopg driver URL, serializes migrations, and can create the first staging Owner without overwriting one. Staff still complete real TOTP. Setup does not seed the live business catalogue. Add synthetic products through the staging admin.

The free staging service is intentionally temporary. Keep one instance. Startup migrations are a convenience for this test blueprint. Move migrations to a controlled pre-deploy step when upgrading to the paid service, define independent backups and storage, and verify schema compatibility with both the incoming and outgoing builds. Publish a clean deployment from Git after reviewing secrets and configuration. No account, hosted service or hosted database was created in this task.


## Staging bundle verification

The bundled React build and lint passed. The standard backend suite passed 29 tests and skipped the optional contention test because its database URL was unset for this rerun. A separate smoke test ran the staging launcher against a fresh local PostgreSQL instance, applied migrations, and passed the Alembic schema check. It verified database readiness, password-gated storefront and API routing, React deep links, 404 responses, initial Owner login requiring authenticator setup, a Secure and HttpOnly session cookie, and repeat bootstrap without resetting the account. The container image build and Render-hosted HTTPS smoke test are pending.

## Decision sources

- [Development status audit](https://chatgpt.com/library?file_id=libfile_b6dcd07f5864819183cfee76889ccbea&account_id=personal)
- [Screen integration map](https://chatgpt.com/library?file_id=libfile_cdcbf545e3948191a305f95fdc393ce1&account_id=personal)
- [Backend acceptance test plan](https://chatgpt.com/library?file_id=libfile_0b42139a1d6881919cc125bfd48001ea&account_id=personal)
- [Render free-service limits](https://render.com/docs/free)
- [Render Blueprint reference](https://render.com/docs/blueprint-spec)
- [Render deploy steps](https://render.com/docs/deploys)
