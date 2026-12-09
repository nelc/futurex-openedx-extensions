Change Log
##########

..
   All enhancements and patches to futurex_openedx_extensions will be documented
   in this file.  It adheres to the structure of https://keepachangelog.com/ ,
   but in reStructuredText instead of Markdown (for ease of incorporation into
   Sphinx documentation and the PyPI description).

   This project adheres to Semantic Versioning (https://semver.org/).

.. There should always be an "Unreleased" section for changes pending release.

Unreleased
**********

* Course learner meta: English title, mandatory flag, goals. ``CourseLearnerMeta`` gains ``title_en`` and
  ``is_mandatory`` (migration ``0016``). ``courses/v1/meta/<course_id>/``: GET (and the PUT answer) adds
  ``title_en``, ``is_mandatory`` and ``goals`` (the course's Studio "Learning outcomes", ``learning_info``); PUT
  accepts ``title_en`` (stripped; empty or null clears it) and ``is_mandatory``, both optional: a field that is not
  sent keeps its stored value, so a client sending only ``level`` and ``learning_mode`` works as before. The learner
  theme program dicts add ``title_en`` and ``is_mandatory``; the single program of an About page also adds ``goals``.
  ``courses/v1/courses/`` adds ``effort`` (raw, null when empty), ``title_en`` and ``is_mandatory`` (subqueries of
  the list query, no query per course) and the filter ``duration_missing=1`` (courses without an effort). New config
  keys ``pages_faq``, ``pages_privacy`` and ``pages_learner_guide``; run ``add_config_access`` after deploying.
  ``courses/v1/meta/<course_id>/`` is also open to the course's own team: ``staff`` or ``instructor`` (Studio's
  "Staff" and "Admin") on that course, or org-wide on its org; other courses still answer 403. The view's other
  roles are unchanged, and no other view's permissions change.

* Learner theme, QA round. The program ``status`` gains ``invite_only`` (an invitation-only course that is not closed
  or full; it takes precedence over upcoming and open); consumers treat an unknown status as ``open``.
  ``learner/v1/programs/`` ``user`` gains ``sso_linked`` (the account has a linked third-party-auth identity).
  ``theme/v1/shell/``: a nav or footer link without an English title gets the theme's own English title when it is one
  of the theme's known pages, and the English ``site_name`` falls back to the tenant's ``PLATFORM_NAME_EN`` before
  ``PLATFORM_NAME``. No migration.
* Tenant registration fields. New endpoint ``config/v1/registration_fields/<tenant_id>/`` reads and writes a
  tenant's custom registration fields (name, ar/en label, required/optional/hidden, dropdown options) as one
  validated set; writes are for system staff only. Learner responses (learners list, learner info, learners of a
  course, enrollments) and their CSV export gain ``custom_fields`` with the fields of the tenants in the caller's
  scope.
* Role-assigned e-mail. When the roles API creates role records for a user, one tenant-branded e-mail is queued per
  user and tenant (edx-ace message ``RoleAssigned``); already-held roles and removals send nothing. Tenant setting
  ``ROLE_ASSIGNED_EMAIL_ENABLED`` turns it off when exactly ``false``. No migration. Version 0.13.20.

* Per-tenant learner theme. New config keys ``learner_theme_allowed`` (``staff_only``: readable by tenant staff,
  writable by system staff only), ``learner_theme_enabled`` and ``entity_identity``. When both switches are on,
  publishing sets the tenant's theme to ``fx-learner`` (parent ``indigo``), the learner MFE URLs,
  ``ENABLE_LEARNER_HOME_MFE``, ``MFE_CONFIG.FX_LEARNER_THEME`` and ``THEME_OPTIONS.interactive_color``; the tenant's
  own previous values are kept in ``FX_LEARNER_THEME_SAVED`` and restored when the theme is switched off. New
  endpoints: ``theme/v1/shell/`` and ``catalog/v1/programs/`` (public, tenant from host), ``learner/v1/programs/``
  and ``learner/v1/certificates/`` (own data), ``courses/v1/meta/<course_id>/`` (level and learning mode). The public
  catalogue is cached per tenant (``FX_CACHE_TIMEOUT_LEARNER_THEME_CATALOG``, default 300 seconds). Theme
  preview is honoured for signed-in requests only. Migrations ``0014`` and ``0015``; run ``add_config_access`` after
  deploying. Version 0.13.19.

* ``download=csv``: the limit of 3 unfinished export tasks now applies per user, per view and per tenant, instead of
  per user and per view across all tenants. The 429 message says "per tenant". Version 0.13.18.

* ``learners/v1/learner_courses/<username>/``: additive changes; without the new parameters the response is the same
  plain list as before, with new fields on each row. Version 0.13.17.

  * ``page`` / ``page_size`` (opt-in): when either is sent, the response is the paginated envelope (``count``,
    ``next``, ``previous``, ``results``; 20 rows by default, at most 100, ordered by course ID) and only the rows of
    the page are serialized, so the live grade is computed for that page only. A page past the end answers 404.
  * ``course_id``: one course ID or a comma-separated list, filtered in the queryset. An invalid course ID answers
    400; a valid one outside the caller's access, or not enrolled, is simply absent from the result.
  * New row fields: ``username``; ``certificate_status``, ``certificate_mode`` and ``certificate_grade`` (the raw
    values of the learner's certificate record, null when there is none); ``certificate_date`` (creation date of a
    downloadable certificate); ``progress.percent`` = complete / (complete + incomplete + locked), 0 to 1, rounded to
    2 decimals, null when the total is 0. The certificate fields are subquery annotations, so they add no query per
    row, and the learner is fetched once per response instead of three times per row.

* Learner search (``search_text`` on the learners lists, ``learner_search`` on the feed, orders and enrollments): a
  search made of digits only (Arabic or Arabic-Indic) matches the national ID only, through its index: an ID starting
  with the digits when there are 6 or more, otherwise the exact ID. It no longer matches digits inside a username,
  email, name or the middle of an ID. Before, every such search scanned all users twice (the page and its count), and
  staff looking up national IDs one by one kept the dashboard read replica at 100% CPU. Text searches are unchanged.
  Version 0.13.16.

* ``learners/v1/learners/<course_id>/``: the per-learner ``certificate_available``, ``course_score`` and
  ``active_in_course`` values are computed for the rows of the requested page only. The page's learner ids are read
  first, then only those rows are annotated, so a course with tens of thousands of learners no longer makes MySQL
  evaluate the subqueries for every learner before applying the page limit. Rows, order and response are unchanged.
  Version 0.13.15.

* Raw counts (the default; ``fx_dashboard.legacy_filtered_counts`` off) now apply the same rule on every endpoint, so
  two endpoints that answer the same question give the same number. Version 0.13.14.

  * ``statistics/v1/total_counts/``: ``certificates_count`` and ``learning_hours`` include hidden courses on the
    cached path too, so ``certificates_count`` equals the sum of the course list's ``certificates_count``; with heavy
    queries on, learning hours no longer drop staff certificates.
  * ``statistics/v1/course_statuses/``: counts hidden courses, so the buckets add up to ``courses_count``.
  * ``learners/v1/learners/``: lists platform staff, superusers and course-team members (``is_active`` is kept), so
    ``count`` equals ``total_counts`` ``learners_count``; ``include_staff`` has no effect. Each learner's courses and
    certificates counts include hidden courses and the learner's course-team courses.
  * ``learners/v1/learner/<username>/``: same rule as the list. Course-team members are found without
    ``include_staff`` (it has no effect), and ``enrolled_courses_count`` / ``certificates_count`` equal the learner's
    row in the list.
  * ``courses/v1/courses/`` with heavy queries on: ``certificates_count`` no longer drops course-team certificates.
  * The legacy flag still restores every previous number. ``courses_count`` includes ``hidden_courses_count``; do not
    add them. Swagger text updated, including the learners list (it no longer claims enrolled users are listed).
* Bulk course progress feed: ``learner_search`` filters the rows to the learners whose full name, username, national
  ID or email contains the text (the same matching as ``learner_search`` elsewhere in ``/api/fx``), for example to look
  up one learner by national ID. The matched learners are resolved once, so the walk has no id windows (pages are
  full, usually one request) and ``count`` is their exact row total. More than 1000 matching learners answers 400.
  Version 0.13.13.
* Payments APIs for the Entity portal (version 0.13.12):

  * ``GET api/fx/payments/v1/tenants/``: payments status of the accessible tenants. ``active`` is true only when
    ``IS_ZEITLABS_PAYMENTS_ENABLED`` is on and the invoice identity and the card gateway settings are complete; it is
    computed from the tenant config on each call.
  * ``GET``/``PATCH api/fx/payments/v1/tenants/<tenant_id>/`` (system staff only): read or change the switch and the
    ``ZEITLABS_PAYMENTS_SETTINGS``, ``HYPERPAY_SETTINGS`` and ``HYPERPAY_MADA_SETTINGS`` values. ``ENTITY_ID`` and
    ``ACCESS_TOKEN`` are write-only (read back as ``is_set`` + last 4 characters); ``API_URL`` must be https on a
    HyperPay host; payments cannot be on with incomplete settings; each change logs the changed key names, never
    values.
  * ``GET api/fx/payments/v1/invoices/`` and ``invoices/<invoice_number>/``: paid invoices of the accessible courses
    as JSON (items, VAT, totals, buyer, seller identity, HyperPay payment id), filterable by ``course_ids`` and
    ``paid_at`` dates.
  * ``GET``/``PUT api/fx/payments/v1/courses/<course_id>/price/`` (system staff only): set the ``no-id-professional``
    mode and its catalogue item together with one sku and one whole-SAR price, and read a per-course readiness report.
  * ``api/fx/payments/v2/orders/`` returns ``transaction_id`` (the HyperPay payment id; null for manual payments).
* Bulk course progress feed: value filters ``progress_min`` / ``progress_max``, ``course_score_min`` /
  ``course_score_max`` (0 to 1; never-graded rows do not match a score filter), ``grade`` (comma-separated, exact) and
  ``passed`` (1 or 0; 0 = failed or never graded). They apply inside each page's id window, so pages stay as fast; with
  any of them ``count`` is null. A bad value answers 400. Version 0.13.11.
* Bulk course progress feed: ``count`` is now fast. It is the sum of per-course counts that ``sync_course_stats``
  keeps in ``CourseStat.progress_count`` (new column, migration ``0013_coursestat_progress_count``), instead of a
  live COUNT over the caller's whole scope, which took minutes for a platform-wide caller in 0.13.9. It is as fresh
  as the last sync, counts learners who unenrolled after starting (so it can be slightly above the rows walked), and
  is null with ``modified_since``. Run ``sync_course_stats --async`` once after the deploy and
  schedule it hourly. The response shape is unchanged. Version 0.13.10.
* The bulk course progress feed (``api/fx/learners/v1/learner_courses/`` without a username) now returns ``count``
  (the total rows of the walk) and ``page`` (1 for the first call) in every response. The total is counted once, on
  the call without a cursor, and carried in the cursor afterwards. Cursors issued before this change still work; their
  walks report ``count`` and ``page`` as null.
* Added the bulk course progress feed: ``api/fx/learners/v1/learner_courses/`` without a username returns one row per
  active enrollment with course completion above zero (national_id, user_id, email, course_id, date_joined,
  last_login, course_score, progress, certificate_available, certificate_date, grade, passed). Each request reads one
  window of 20,000 enrollment ids (up to ``page_size`` rows, 1000 by default and at most), so pages can be short or
  empty: follow ``next`` until it is null. No total count, optional ``modified_since`` filter. All values come from
  stored data in one query per page. The per-learner route with a username is unchanged.

* SECURITY (ADR 0009 addendum F2, no deprecation window): ``redirect/set_theme_preview/`` (unauthenticated) followed
  any ``next`` value: an open redirect, and the value was written into a JavaScript string with HTML escaping only.
  ``next`` is now accepted only as a path of this site (one leading ``/``) or an absolute URL on the request host or
  one of the platform's tenant hosts; anything else (``//host``, backslash forms, ``javascript:``, other hosts,
  control characters, an empty value) answers 400, before both the redirect and the interstitial page, and the value
  is JavaScript-escaped in the page. Version 0.13.15.

0.1.0 – 2024-03-05
**********************************************

Added
=====

* First release on PyPI.
