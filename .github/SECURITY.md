# Security Policy

## Supported Versions

Security fixes are made on `main`. Until the first release, the latest `main` is the only
supported version.

## Reporting a Vulnerability

**Please do not report security vulnerabilities through public GitHub issues.**

Instead, please report them through GitHub's private vulnerability reporting:

1. Open the [private vulnerability report form](https://github.com/endavis/infrafoundry/security/advisories/new)
2. Fill out the form with details

Include as much information as possible:
- Type of vulnerability
- Affected versions
- Steps to reproduce
- Potential impact
- Suggested fix (if any)

### What to Expect

- **Acknowledgment:** We will acknowledge receipt within 48 hours
- **Assessment:** We will assess the vulnerability and determine severity
- **Updates:** We will keep you informed of progress every 7 days
- **Resolution:** We aim to release a fix within 90 days for high-severity issues
- **Credit:** We will credit you in the [Hall of Fame](#hall-of-fame) (unless you prefer to remain anonymous)

## Security Update Process

A finding takes one of two tracks, depending on the code it is in.

### The package

This track covers `src/`, the code released to users.

1. **Assessment:** Verify and assess the reported vulnerability, keeping the command and its output
2. **Advisory:** File the finding as a private draft security advisory, and prepare the fix locally. Open the issue and push the branch only when the fix is ready.
3. **Fix in the open, worded neutrally:** The fix takes the normal Issue → Branch → PR → Merge flow, so CI, code scanning and the branch rules apply to it. The issue, PR and commit messages describe the change and never the bypass, reproduction commands or the advisory.
4. **Release:** Release a patched version soon after the merge
5. **Close:** After the release, close the advisory without publishing it, with the same command as for [development tooling](#development-tooling)

The fix diff is public between the push and the release. Accepting that is the price of running the same checks as any other change to `src/`.

**Private fork exception.** The repo admin may choose the advisory's temporary private fork instead, for example for a critical finding under embargo. GitHub runs no CI on pull requests in a temporary private fork, and does not enforce the target branch's protection rules when the advisory is merged, so such a fix skips the status checks, CodeQL results, signed commits and merge rules. Run the full `doit code_check` locally first. AI agents must ask the repo admin before creating a private fork.

### Development tooling

This track covers `tools/`, the AI agent hooks and the `doit` tasks. That code runs only on a developer's machine. The AI command hook is a guardrail, not a security boundary ([ADR-9019](../docs/decisions/9019-the-dangerous-command-hook-is-a-guardrail-not-a-security-boundary.md)).

1. **Report:** Reproduce the finding, keeping the command and its output, and file it as a private draft security advisory.
2. **Fix in the open, worded neutrally:** The fix takes the normal Issue → Branch → PR → Merge flow, so CI runs on it. The issue, PR and commit messages describe the change, such as "compare the example to HEAD by content". They never describe the bypass, include reproduction commands or name the advisory.
3. **Close:** After the merge, close the advisory without publishing it:
   `gh api -X PATCH repos/{owner}/{repo}/security-advisories/<ghsa_id> -f state=closed`.
   No CVE is requested.

The fix diff is public between push and merge. That is accepted for development tooling, whose exposure is an agent working in the repository, not users of a release. Temporary private forks would keep it private, but CI does not run in them and a fork PR can be merged only from the advisory page.

Projects created from the template pick up these fixes by syncing with it. The session-start update notice tells them when they are behind ([Update notice at session start](../docs/template/updates.md#update-notice-at-session-start)).

## Vulnerability Disclosure Policy

- We follow coordinated disclosure
- Security advisories are closed without publishing them: for the package after a fix is released, for development tooling after the fix is merged
- We request a 90-day embargo period for critical vulnerabilities
- Reporters are credited in the [Hall of Fame](#hall-of-fame), unless they prefer to stay anonymous. The credit names the person, not the finding.

## Security Best Practices

When using this package:

1. **Keep Updated:** Always use the latest version
2. **Review Dependencies:** Regularly audit dependencies for known vulnerabilities
3. **Secure Configuration:** Follow security best practices in configuration
4. **Environment Variables:** Never commit secrets to version control
5. **Access Control:** Limit access to production systems

## Known Security Considerations

### Environment Variables

This package may read sensitive data from environment variables. Always:
- Use `.envrc.local` for secrets (git-ignored)
- Never commit `.env` files with real credentials
- Use secrets management in production (e.g., AWS Secrets Manager, HashiCorp Vault)

### Dependencies

We use automated tools to monitor dependencies:
- Dependabot for dependency updates
- GitHub Security Advisories for known vulnerabilities
- Regular security audits with `doit deps_audit` (pip-audit)

### Untrusted Branches

Review a branch you don't trust — a fork PR, a dependabot branch, any contributor branch you
haven't read — before running anything on it, `doit` included. Tools that read config from the
working tree (`pre-commit`, `doit`, `uv`) read whatever is checked out, so checking out the branch
is already enough to run its code if the tool fires automatically; see issue #1033 for the case
that prompted this.

The same goes for starting an AI agent in a checkout of the branch, because the agent loads that
checkout's instruction files, skills and hooks, and for approving a fork PR's CI run, which runs the
PR's code on GitHub's runners. Which PRs wait for that approval is a repository setting: see
[Fork pull request approval](../docs/development/github-repository-settings.md#fork-pull-request-approval).

Read the diff on GitHub or with `gh pr diff <number>`, which checks nothing out. Look first at
changes to:

- **Agent configuration:** `AGENTS.md`, `.claude/`, `.agents/`, `.codex/`, `.copilot/`, `.github/`
- **Code that runs:** `tools/`, `tests/`, `pyproject.toml`, `uv.lock`, `.pre-commit-config.yaml`

## Security Audit

Run a security audit of dependencies:

```bash
# Install the security extra with the other development tools
doit install_dev

# Run security audit
doit deps_audit
```

## Bug Bounty Program

We currently do not have a bug bounty program.

## Hall of Fame

We recognize security researchers who help us keep this project secure:

<!-- Add contributors here as vulnerabilities are reported and fixed -->

- *Your name could be here!*

## Questions?

If you have questions about this security policy, please open a GitHub issue with the "security" label. Issues are public, so never report a vulnerability in one: use the [private vulnerability report form](https://github.com/endavis/infrafoundry/security/advisories/new).

---

Last updated: 2027-01-01
