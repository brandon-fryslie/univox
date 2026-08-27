# Local fork status

This checkout is a clone of `fhsiao/univox`, not a fork. `origin` points at the
upstream repository directly, and there is no write access to it.

## Where the work goes

Work lands as focused commits on a local branch and stays there. If any of it ever
needs to leave this machine it goes to a fork created under this account; no upstream
pull request is planned.

The reasoning matters more than the rule, because it decides how to split commits.
Two kinds of change live here and they have different destinations:

- **Host-specific Apple Silicon enablement** — the native MPS inference services, the
  `scripts/apple-container/` tooling, the hosts and browser-URL shims. None of this is
  upstream-shaped. It exists because Metal does not pass through into the Linux VMs
  Apple's `container` runtime uses, which is not upstream's problem to solve.
- **Architecture-portability fixes** — anything that makes an image build on arm64, or
  repairs something broken regardless of platform. This is the only part that would
  ever be worth offering upstream.

Keeping those in separate commits is what preserves the option to offer the second
kind later without dragging the first kind along. That is a reason to keep them apart,
not a reason to send them now.

## Credentials

The `.env` deleted in commit `9d47f6c` remains retrievable from that commit's parent,
and the upstream repository is public. None of those credentials belong to this
account, so rotating them and purging the blob are both upstream's to do. Treat every
value in that file as public and never reuse one.

`.env` is gitignored and must stay out of every commit.
