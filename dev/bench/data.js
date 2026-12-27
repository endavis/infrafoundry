window.BENCHMARK_DATA = {
  "lastUpdate": 1798330473773,
  "repoUrl": "https://github.com/endavis/infrafoundry",
  "entries": {
    "Benchmark": [
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "502ec7f10fe658b238348150db3989cbe1903abb",
          "message": "chore: reformat test files that fail format and lint checks (merges PR #1306, addresses #1305)\n\n* chore: reformat test files that fail format and lint checks\n\nRun ruff format on 8 test files whose lines no longer fit the format and\nline-length rules. Formatting only.\n\nAddresses #1305\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* chore: retrigger ci after enabling actions\n\nEmpty commit: the PR was opened while Actions was disabled, so no\npull_request workflow ran.\n\nAddresses #1305\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-08T12:04:05Z",
          "tree_id": "2c5fe6d8fd2c3fc3a5f6544d7fa6d121b93b6722",
          "url": "https://github.com/endavis/infrafoundry/commit/502ec7f10fe658b238348150db3989cbe1903abb"
        },
        "date": 1794139493035,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7092.4362746477345,
            "unit": "iter/sec",
            "range": "stddev: 0.00002414798036294064",
            "extra": "mean: 140.99527458209948 usec\nrounds: 8136"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "cab40a033cfb04dec4902a1b8719983b540f3932",
          "message": "feat: make blueprint base tags and cloud-init snippets storage configurable (merges PR #1304, addresses #1303)\n\nAdd a base_tags input to the ontap-cluster and opnsense-vm blueprints,\ndefaulting to the tags each vm.yaml hardcoded; extra_tags still appends.\nAdd a cloud_init_snippets_storage input to aiqum, console-connector and\nservice-vm, emitted on the VM only when set so the template default still\napplies. With neither input set the rendered VM config is unchanged.\n\nAddresses #1303\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-08T12:18:25Z",
          "tree_id": "8507258af4aaa5e139fb92a48648b55fb58db3dc",
          "url": "https://github.com/endavis/infrafoundry/commit/cab40a033cfb04dec4902a1b8719983b540f3932"
        },
        "date": 1794140341322,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 14598.340504123635,
            "unit": "iter/sec",
            "range": "stddev: 0.000017535318201459103",
            "extra": "mean: 68.50093678233681 usec\nrounds: 15850"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "3692ad7c06ba107589c053a090d164408fd63322",
          "message": "refactor: give provider validators a shared validate(context) contract (merges PR #1308, addresses #1307)\n\n* refactor: add a shared validation context and validator protocol\n\nAdd ValidationContext and run_validators to core.validation and the\ngeneric SpecializedValidator protocol to core.protocols: every provider\nsub-validator will take one typed, frozen context object.\n\nAddresses #1307\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* refactor: remove the unused resource validator helper\n\nResourceValidator and BaseProviderValidator.validate_resource_exists\nhad no callers in the package. BaseProviderValidator itself stays: the\nAPI validators build on it.\n\nBREAKING CHANGE: ResourceValidator is no longer exported from\ninfrafoundry.core.validation_helpers, and\nBaseProviderValidator.validate_resource_exists is removed.\n\nAddresses #1307\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* refactor: move esxi validators to the shared validate(context) contract\n\nEach esxi sub-validator subclasses SpecializedValidator and takes a typed\ncontext; the provider validator builds the context and runs them with\nrun_validators in the existing order. Test changes are limited to how\nvalidate() is called.\n\nAddresses #1307\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* refactor: move kubernetes validators to the shared validate(context) contract\n\nEach kubernetes sub-validator subclasses SpecializedValidator and takes a typed\ncontext; the provider validator builds the context and runs them with\nrun_validators in the existing order. Test changes are limited to how\nvalidate() is called.\n\nAddresses #1307\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* refactor: move oci validators to the shared validate(context) contract\n\nEach oci sub-validator subclasses SpecializedValidator and takes a typed\ncontext; the provider validator builds the context and runs them with\nrun_validators in the existing order. Test changes are limited to how\nvalidate() is called.\n\nAddresses #1307\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* refactor: move opnsense validators to the shared validate(context) contract\n\nEach opnsense sub-validator subclasses SpecializedValidator and takes a typed\ncontext; the provider validator builds the context and runs them with\nrun_validators in the existing order. Test changes are limited to how\nvalidate() is called.\n\nAddresses #1307\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* refactor: move proxmox validators to the shared validate(context) contract\n\nEach proxmox sub-validator subclasses SpecializedValidator and takes a typed\ncontext; the provider validator builds the context and runs them with\nrun_validators in the existing order. Test changes are limited to how\nvalidate() is called.\n\nAddresses #1307\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* test: enforce the validator contract for every provider validator\n\nDiscover every class under providers/*/validators and assert it\nsubclasses SpecializedValidator with validate(self, context).\n\nAddresses #1307\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* docs: record the validator contract in an adr and the provider guide\n\nAddresses #1307\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-08T13:58:34Z",
          "tree_id": "f16908f0bde4b6af845dd76bf3ff3474c2580713",
          "url": "https://github.com/endavis/infrafoundry/commit/3692ad7c06ba107589c053a090d164408fd63322"
        },
        "date": 1794146354971,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 14648.611387971343,
            "unit": "iter/sec",
            "range": "stddev: 0.000017973601165972792",
            "extra": "mean: 68.26585629960438 usec\nrounds: 16263"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "3b1a3ef39af1e71f0d4a30714d7edaad801103b2",
          "message": "chore: tighten url and host assertions that code scanning flags (merges PR #1310, addresses #1309)\n\nCheck the exact URL host, CRD check name and rendered ingress host line\ninstead of a substring match.\n\nAddresses #1309\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-08T14:08:48Z",
          "tree_id": "b4842a77c6eb22466a8515f4608564a9967fa72d",
          "url": "https://github.com/endavis/infrafoundry/commit/3b1a3ef39af1e71f0d4a30714d7edaad801103b2"
        },
        "date": 1794146964139,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 14857.096896955089,
            "unit": "iter/sec",
            "range": "stddev: 0.000017774589042885767",
            "extra": "mean: 67.30790052294446 usec\nrounds: 16064"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "c7c78735d0b72116745a26edf3c543f29be94490",
          "message": "fix: pass tailscale oauth client secret to the cloudinit module as auth_key (merges PR #1312, addresses #1311)\n\nThe tailscale/tailscale/cloudinit 0.0.11 module accepts client_id and\nclient_secret only together with id_token or audience, so OAuth mode\nfailed its precondition on every instance. OAuth mode now passes the\nclient secret as the module's auth_key and no longer renders client_id\nor client_secret.\n\n- OAuth mode requires a non-empty advertise_tags, since Tailscale\n  requires tags for OAuth-generated keys.\n- oauth.client_id_secret is optional and unused; it is still\n  type-checked when present and is no longer a terraform secret.\n- The OAuth provider tests that asserted the old module arguments now\n  assert the fixed output. New tests evaluate the module precondition\n  over the rendered block and check that no secret value lands in the\n  generated .tf files.\n\nAddresses #1311\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-08T14:29:01Z",
          "tree_id": "236701221b8e29bcdfa2253c0b4aadea41fa6fef",
          "url": "https://github.com/endavis/infrafoundry/commit/c7c78735d0b72116745a26edf3c543f29be94490"
        },
        "date": 1794148181811,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7845.568278975872,
            "unit": "iter/sec",
            "range": "stddev: 0.000009632106336161917",
            "extra": "mean: 127.46049291034096 usec\nrounds: 8322"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "acfc56b05d8636b0c0dea533499ecbaf278307f7",
          "message": "refactor: consolidate opnsense identity helpers into a shared module (merges PR #1313, addresses #908)\n\nThe description-suffix identity helpers were copied into the firewall\nrule, NAT rule and cron job services, and the marker probe regex into\ntheir three validators. They now live once in services/_identity.py:\n_IDENTITY_PATTERN, _IDENTITY_PROBE, OpnsenseDriftError, encode_identity,\nparse_identity, plus a new has_identity_marker() that the six guard\nsites call instead of the private probe regex.\n\n- parse_identity takes a keyword-only record_label so each service's\n  drift-error message keeps its exact text.\n- The services re-export OpnsenseDriftError, encode_identity and\n  parse_identity, so existing imports and tests are unchanged, and\n  OpnsenseDriftError is now a single class object.\n- New test_identity.py covers the shared contract and the type\n  identity across the three service modules.\n\nAddresses #908\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-08T14:45:27Z",
          "tree_id": "4ab4c5fc16ed730218c15fe62fde6e53c18dab96",
          "url": "https://github.com/endavis/infrafoundry/commit/acfc56b05d8636b0c0dea533499ecbaf278307f7"
        },
        "date": 1794149177165,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7806.870155089919,
            "unit": "iter/sec",
            "range": "stddev: 0.00001000253315565545",
            "extra": "mean: 128.09230589649562 usec\nrounds: 8310"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "925a25e623e2a33e668a22dc5750ad377b7aee7d",
          "message": "fix: register secret backend plugins before secret resolver lookups (merges PR #1315, addresses #1314)\n\nSecretResolver looked backends up in the plugin registry, but nothing\never discovered the secret_backend plugins declared under the\ninfrafoundry.secrets entry points, so every secret:// URI failed with\n\"No plugins of type 'secret_backend' are registered\".\n\nensure_secret_backends_registered() discovers the installed backends\nand registers the ones missing from the registry; _get_backend calls it\nbefore the lookup. It is idempotent and serialised by a lock, and it\nleaves backends a caller registered explicitly untouched.\n\nA regression test resolves secret://env_secrets/... through the real\nregistry with no patching.\n\nAddresses #1314\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-08T15:32:10Z",
          "tree_id": "77fb1ff4c57c93e5cec4a9f24b147844f4f47771",
          "url": "https://github.com/endavis/infrafoundry/commit/925a25e623e2a33e668a22dc5750ad377b7aee7d"
        },
        "date": 1794151974973,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12868.777075447735,
            "unit": "iter/sec",
            "range": "stddev: 0.000021048114311293117",
            "extra": "mean: 77.707461566639 usec\nrounds: 13660"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "1fb362f249c59b48a55be106e11466d0f0d07fb1",
          "message": "feat: add system.users and system.groups direct-API resources for opnsense (merges PR #1316, addresses #805)\n\n* feat: add system.users and system.groups direct-API resources for OPNsense\n\nAdd list-shape opnsense.system.users and opnsense.system.groups with\nservices, managers, validators, endpoints and loader registration.\nGroup member_refs resolve to live uids through the sibling-resource\npattern. Secret fields must be secret:// references, and uid 0 is never\ndeleted. ADR-0014 and the resource coverage doc are updated, including\nthe write semantics still unverified against a live firewall.\n\nAddresses #805\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* fix: apply live-test findings to opnsense system users and groups\n\nA live plan/apply against a test firewall showed that the API never\nreturns a user's password and that the box assigns uid and gid itself,\nso every plan showed an update and every apply re-sent the password.\n\n- password is a secret:// URI holding the plaintext; the box hashes it.\n  It is written on add only, or on update when update_password: true is\n  set, and never compared. A bcrypt-looking value is rejected.\n- uid and gid are rejected by the validator as box-assigned and are no\n  longer written or compared. The uid 0 guard keys off the live uid.\n- Users take description (wire descr), matching groups.\n- The validator reports unknown keys at validation time.\n- The uid 0 warning is logged only when a delete was otherwise planned.\n- ADR-0014 and the coverage doc record the measured behaviour.\n\nAddresses #805\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-08T15:46:46Z",
          "tree_id": "473236570f0536a538858a7541c33776fbf8a026",
          "url": "https://github.com/endavis/infrafoundry/commit/1fb362f249c59b48a55be106e11466d0f0d07fb1"
        },
        "date": 1794152852428,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9449.999872408516,
            "unit": "iter/sec",
            "range": "stddev: 0.000014327408592809188",
            "extra": "mean: 105.82010724886186 usec\nrounds: 10443"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "04da5346a63940dbdabac29da73c087b9d09c315",
          "message": "feat: add trust.cas and trust.certs direct-API resources for opnsense (merges PR #1317, addresses #807)\n\n* feat: add trust.cas and trust.certs direct-API resources for opnsense\n\nManage the OPNsense Trust System CAs and certificates as list-shape\ndirect-API types. Identity is the live descr; secrets resolve from\nsecret:// URIs in the managers only. Certs resolve ca_ref to the CA\nrefid through the sibling-resource pattern (ca_refids_by_name is\nreusable). Rows in use, and CAs that look ACME-issued, are never\ndeleted. Amends ADR-0014 and ADR-0018 and the coverage doc.\n\nAddresses #807\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* docs: record live-test results for opnsense trust cas and certs\n\nA live plan and apply on a test firewall, with a throwaway CA and\ncertificate that were removed afterwards, verified the import action\nvalues, caref linking, idempotent re-plans, in-place re-import of a\nchanged crt on set, and cert-before-CA deletes. The box ignores\ncert_type on import; the stored type follows the certificate.\n\nAlso fix the coverage doc's YAML example: entry fields go under\nconfig:, which the nested loader requires.\n\nAddresses #807\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-08T15:58:58Z",
          "tree_id": "ab0eb707c7fbeb917499387904f1b36b5da8e24d",
          "url": "https://github.com/endavis/infrafoundry/commit/04da5346a63940dbdabac29da73c087b9d09c315"
        },
        "date": 1794153576945,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12196.149637215416,
            "unit": "iter/sec",
            "range": "stddev: 0.000024865465173524635",
            "extra": "mean: 81.99309042163546 usec\nrounds: 13614"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "b8ab0ea5d3b99d5e0c3b622f88b3870e572eeac8",
          "message": "feat: add openvpn.instances client resource for opnsense direct-API (merges PR #1318, addresses #808)\n\n* feat: add openvpn.instances client resource for opnsense direct-API\n\nManage OpenVPN client instances on the modern MVC API\n(openvpn/instances/*) as a list-shape openvpn.instances type, identified\nby description. ca_ref resolves to a trust.cas refid; username and\npassword are secret:// URIs, the password is write-only and sent on\nupdate only with update_password. Server instances are never matched or\ndeleted. The legacy os-openvpn-legacy surface has no REST API and stays\nunmanaged; ADR-0013/0014/0018 and the coverage doc record that cutover\nrecreates the client on the modern API.\n\nAddresses #808\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* fix: apply live-test findings to opnsense openvpn instances\n\nA live plan and apply on a test firewall, with a throwaway disabled\nclient and CA that were removed afterwards, found two problems:\n\n- Every config failed to parse: the nested loader copies the entry\n  name into config, and name was not an allowed key. It is now, with a\n  regression test that parses through the real loader.\n- add was rejected with \"instance.vpnid: A value is required\". vpnid is\n  now an optional YAML integer: when set it is written and compared,\n  when omitted add allocates max(live and explicit ids) + 1, and update\n  payloads always carry one. The validator rejects duplicates.\n\nThe docs now record the measured behaviour: set keeps omitted fields,\nre-plans are idempotent, the password reads back but is not compared,\nand deletes run instance, certificates, CAs.\n\nAddresses #808\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-08T16:48:50Z",
          "tree_id": "143964d1be5f8ed1f1b0d34df90b8ffca348ead8",
          "url": "https://github.com/endavis/infrafoundry/commit/b8ab0ea5d3b99d5e0c3b622f88b3870e572eeac8"
        },
        "date": 1794156578321,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7594.773795916368,
            "unit": "iter/sec",
            "range": "stddev: 0.000012253201604903703",
            "extra": "mean: 131.66949100415468 usec\nrounds: 8226"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "6312a1a890ba7492fdc1733276b288135768370f",
          "message": "feat: add syslog.settings direct-API singleton for opnsense (merges PR #1323, addresses #804)\n\n* feat: add syslog.settings direct-API singleton for opnsense\n\nManage the general section of the OPNsense syslog settings (enabled,\nlog_local, max_preserve, max_file_size) as the dict singleton\nopnsense.syslog.settings. Sparse comparison, whole live section echoed\non write, destroy is a no-op, and a syslog_reconfigure finalization\nhook reconfigures the service once per apply. Remote destinations stay\nout of scope.\n\nAddresses #804\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* docs: record live verification of syslog.settings set and reconfigure\n\nApplied a max_preserve change on a test firewall and restored it. The set\ncall with the syslog envelope and syslog/service/reconfigure both worked,\nthe destinations list was left alone, and a re-plan showed no update.\n\nAddresses #804\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-08T18:10:29Z",
          "tree_id": "1b8bc403b17a35cf359783ad2a6649ea0f346b18",
          "url": "https://github.com/endavis/infrafoundry/commit/6312a1a890ba7492fdc1733276b288135768370f"
        },
        "date": 1794161477995,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7578.276066590207,
            "unit": "iter/sec",
            "range": "stddev: 0.00001846050252987994",
            "extra": "mean: 131.95613239911214 usec\nrounds: 8278"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "2e7be21e8ec4f11aa9bb378db6fe8c395a5cd9b1",
          "message": "feat: add unbound.settings direct-API singleton for opnsense (merges PR #1324, addresses #1091)\n\n* feat: add unbound.settings resource for opnsense unbound general and advanced settings\n\nAdd a direct-API singleton covering the Unbound general and advanced\nsettings. The three advanced fields owned by unbound.advanced are\nrejected here, so the two types never write the same field. Includes\nvalidator, config migrate extractor, docs and ADR-0014 amendment.\n\nAddresses #1091\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* docs: record live verification of unbound.settings set and reconfigure\n\nToggled an advanced field on a test firewall and restored it. The set call\nwith the unbound envelope and unbound/service/reconfigure both worked, and a\nre-plan showed no update. The same envelope is what unbound.advanced writes,\nso its unverified note is updated too.\n\nAddresses #1091\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-08T18:18:44Z",
          "tree_id": "9244004ec2138a341fd391706db188328d2d68c8",
          "url": "https://github.com/endavis/infrafoundry/commit/2e7be21e8ec4f11aa9bb378db6fe8c395a5cd9b1"
        },
        "date": 1794161964983,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 15705.36874778418,
            "unit": "iter/sec",
            "range": "stddev: 0.00001599862429175935",
            "extra": "mean: 63.67249416802689 usec\nrounds: 16804"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "078bb284df51930353dc2efa427556111c345957",
          "message": "feat: add hostdiscovery direct-API singleton for opnsense (merges PR #1325, addresses #792)\n\n* feat: add hostdiscovery direct-API singleton for opnsense\n\nAdd opnsense.hostdiscovery (renamed from the proposed hostwatch to match the\n/api/hostdiscovery/ wire API): enabled, promisc, verbose, skip_nets,\ninterface, expire4_interval and expire6_interval, with a validator,\nreconfigure finalization hook, extractor, docs and ADR-0014/0016 updates.\n\nAddresses #792\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* fix: accept deletes_only in HostDiscoveryManager.apply\n\nHostDiscoveryManager sets SPLIT_DELETE_PHASE, so the direct runner calls\napply() with deletes_only. The method did not accept it, and a live apply\nfailed with a TypeError before writing anything. The delete phase is now a\nno-op that neither reads nor writes the box.\n\nA registry-wide test checks that every SPLIT_DELETE_PHASE manager's apply()\ntakes deletes_only, so this mismatch is caught in unit tests.\n\nAddresses #792\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* docs: record live verification of hostdiscovery set and reconfigure\n\nOn a test firewall, config migrate output planned with no update, and a\nverbose change went through set and reconfigure, re-planned clean, and was\nrestored. The wire field names are confirmed by the same run.\n\nAddresses #792\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-08T18:28:56Z",
          "tree_id": "a96eda1b058c1e79c8c64ceb7557090b9c129e1c",
          "url": "https://github.com/endavis/infrafoundry/commit/078bb284df51930353dc2efa427556111c345957"
        },
        "date": 1794162573531,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7843.513397102886,
            "unit": "iter/sec",
            "range": "stddev: 0.000008283177652925946",
            "extra": "mean: 127.49388563157989 usec\nrounds: 8289"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "36b2fd9774291042f21a32141cad86bd7248d706",
          "message": "chore: record live login verification for opnsense system.users (merges PR #1326, addresses #1322)\n\nOn a test firewall, a throwaway user with the dashboard privilege and a\nsecret:// password could log in to the web GUI, and a wrong password was\nrejected. After a rotation with update_password, the new password logged in\nand the old one was rejected. The user was then removed and the box returned\nto its starting state.\n\nRecorded in the system.users section of ADR-0014 and in the coverage doc.\n\nAddresses #1322\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-09T10:16:41Z",
          "tree_id": "3e32d36b049445145c3c98c33c5ee7a549500d3f",
          "url": "https://github.com/endavis/infrafoundry/commit/36b2fd9774291042f21a32141cad86bd7248d706"
        },
        "date": 1794219442683,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12823.412321875385,
            "unit": "iter/sec",
            "range": "stddev: 0.000022028556335205256",
            "extra": "mean: 77.98236342241806 usec\nrounds: 14446"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "7937f3cfa1269ad284d30dbd10c4085995287274",
          "message": "fix: add migrate for opnsense syslog.settings so config migrate works (merges PR #1330, addresses #1328)\n\nfix: add migrate to opnsense syslog.settings manager\n\nSyslogSettingsManager had no migrate(), so config migrate for\nsyslog.settings crashed with AttributeError. Add it, following\nUnboundSettingsManager, exporting the general settings as\nopnsense.syslog.settings YAML. Add extractor round-trip tests and a\nguard that every registered OPNsense extractor manager has migrate.\n\nAddresses #1328\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-09T12:09:03Z",
          "tree_id": "fb8899892d0d848d8e2a082ea06f14cbd0758958",
          "url": "https://github.com/endavis/infrafoundry/commit/7937f3cfa1269ad284d30dbd10c4085995287274"
        },
        "date": 1794226187665,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10582.96644561185,
            "unit": "iter/sec",
            "range": "stddev: 0.000004691968953184645",
            "extra": "mean: 94.49146467006354 usec\nrounds: 11152"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "ae602128a1f7b370cf5ec41d4fd34bfb68f0905a",
          "message": "feat: add a disk_size option to the opnsense-vm blueprint (merges PR #1331, addresses #1329)\n\nAdd an optional disk_size (GiB) to the opnsense-vm blueprint, passed to the\nProxmox provider as a disk_size VM field for disk-image VMs.\n\n- ova_vms.tf.j2: disk_size joins triggers_replace; after the image is imported\n  and before first boot, qm resize runs only when disk_size is larger than the\n  image's virtual size (qemu-img info), otherwise a skip is logged. The\n  \"at least the image size\" check lives at apply time, not in the validator,\n  by decision: the validator cannot know the remote image's size.\n- VMConfigValidator: disk_size must be a positive integer; a warning is given\n  when it is set on a VM without disk_image_source.\n- Blueprint: disk_size input (default 0 keeps the image size); the bootstrap\n  expect script runs an idempotent gpart recover/resize + growfs step only\n  when disk_size is set, never failing the bootstrap.\n- Without disk_size the generated Terraform is byte-for-byte unchanged\n  (pinned by a digest test).\n\nUnverified: whether the nano image grows its root filesystem on first boot by\nitself, and the bootstrap grow step, are untested until a live rebuild.\n\nAddresses #1329\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-09T12:15:16Z",
          "tree_id": "e0382d528e72f9f79cdda2bf74eee25f2802f7c3",
          "url": "https://github.com/endavis/infrafoundry/commit/ae602128a1f7b370cf5ec41d4fd34bfb68f0905a"
        },
        "date": 1794226563111,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12683.529272295224,
            "unit": "iter/sec",
            "range": "stddev: 0.00002620655708557622",
            "extra": "mean: 78.84240880685404 usec\nrounds: 13762"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "d3db672bbd19d060b40f95421bb0c218db4590e8",
          "message": "fix: let the opnsense-vm bootstrap open the api on the lan address (merges PR #1334, addresses #1332)\n\nA fresh box only passes TCP 443 to its WAN address, so an environment whose\napi_url is the LAN address cannot reach it after a rebuild until the declared\nrules are restored through that same API.\n\nAdd an opt-in api_allow_lan blueprint input (default false). When set, the\nbootstrap adds a second WAN pass rule from api_allow_cidr to the LAN address.\nThe README documents the input and the WAN-address override for boxes built\nwithout it.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-09T12:41:02Z",
          "tree_id": "f542d4397f4c7166506c787527016cde411f531b",
          "url": "https://github.com/endavis/infrafoundry/commit/d3db672bbd19d060b40f95421bb0c218db4590e8"
        },
        "date": 1794228102037,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 11194.884813534318,
            "unit": "iter/sec",
            "range": "stddev: 0.000005565002023639638",
            "extra": "mean: 89.3265108713782 usec\nrounds: 12326"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "d808d7d8b68444740aa790af73a58540943deade",
          "message": "feat: add acmeclient direct-api resources for the opnsense acme client plugin (merges PR #1335, addresses #790)\n\nAdd five direct-API types for os-acme-client: acmeclient.settings (singleton)\nand acmeclient.accounts, .validations, .actions and .certs (lists). The four\nlists share one table-driven engine, delete only managed rows, and have\nconfig migrate extractors. Certs reference accounts, validations and actions\nby handle; the runner now accepts a tuple SIBLING_RESOURCE_TYPE so one manager\ncan resolve several sibling types. One acmeclient_reconfigure hook fires per\napply.\n\nThe renewal cron job is plugin-managed: UpdateCron is never diffed, and a\nsettings apply with the plugin and auto-renewal on calls fetchCronIntegration.\nDNS credential fields pass through verbatim as secret:// URIs; the validator\nrejects another provider's fields and requires dns_cf_token for dns_cf.\nPlugin endpoints are a new EndpointKind.PLUGIN, exempt from the core spec\ncheck. Apply never registers accounts or signs certificates.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-09T13:22:54Z",
          "tree_id": "e35236542fc62da6d6088006a535de20994a6742",
          "url": "https://github.com/endavis/infrafoundry/commit/d808d7d8b68444740aa790af73a58540943deade"
        },
        "date": 1794230615728,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7690.6307593084375,
            "unit": "iter/sec",
            "range": "stddev: 0.00001843843192026428",
            "extra": "mean: 130.02834634722765 usec\nrounds: 8350"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "d55ab32fc4bd24e690dbe059c9c94a771ad2cff3",
          "message": "fix: read hidden opnsense outbound nat rules and manage the snat mode (merges PR #1336, addresses #1333)\n\nOn OPNsense 26.1, firewall/source_nat/searchRule omits manual outbound rules\nwhile the outbound NAT mode is automatic or disabled. InfraFoundry saw every\ndeclared outbound rule as absent and added it again on each apply.\n\nThe outbound read now checks the mode first and, when the search would hide\nmanual rules, reads them from the model (firewall/source_nat/get). Hybrid,\nadvanced and pre-26.1 boxes keep the search, which carries raw port ranges.\n\nAdd a firewall.source_nat singleton with snat_mode, applied before\nfirewall.nat through a source_nat_apply finalization hook, with a validator\nand a config migrate extractor. It fails clearly on boxes without the 26.1\nmodel field. Plan warns when enabled outbound rules are declared and the\neffective mode leaves them inert. NAT rule add and update now raise on a\nfailed write.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-09T14:15:38Z",
          "tree_id": "654c911f6dcbe5f750d4e01edb4f5fd6f2f61c04",
          "url": "https://github.com/endavis/infrafoundry/commit/d55ab32fc4bd24e690dbe059c9c94a771ad2cff3"
        },
        "date": 1794233777471,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 15730.331779186672,
            "unit": "iter/sec",
            "range": "stddev: 0.00001536188187967614",
            "extra": "mean: 63.571449988304344 usec\nrounds: 16876"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "d0311da3490eab47e965b547bc928e1aa19113b3",
          "message": "fix: keep migrated opnsense names clear of names already in the env (merges PR #1338, addresses #1337)\n\nconfig migrate for the acmeclient list types derived handles from the live\nrows and de-duplicated them only within one type, but resource names must be\nunique across the whole opnsense provider. A certificate CN slug could match\nan unbound host override name, and the env then failed to load.\n\nThe four acmeclient migrates now share one handle assignment over all four\ntypes, in dependency order. A row whose identity already has an entry of its\nown type in the env keeps that entry's name, so re-running migrate and\nhand-renamed handles are stable and certificate references follow them. Every\nother row gets a slug that skips all opnsense names in the env, suffixed -2,\n-3 and so on. Host override migrate, which synthesizes names in the same\nslug space, reserves the other types' names the same way and also\nde-duplicates within its own type.\n\nA duplicate resource name now raises DuplicateResourceNameError (a\nconfiguration error, IF-CONFIG-002, still a ValueError) and names each\nlocation's resource type, instead of surfacing as IF-GENERAL-001.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-09T14:53:57Z",
          "tree_id": "6e2af3d350ab8227e931ebb3608923bc976a478e",
          "url": "https://github.com/endavis/infrafoundry/commit/d0311da3490eab47e965b547bc928e1aa19113b3"
        },
        "date": 1794236080794,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10261.632344353933,
            "unit": "iter/sec",
            "range": "stddev: 0.000011056042951928009",
            "extra": "mean: 97.45038278926562 usec\nrounds: 11121"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "69024f41746de30f3255bbcc11af15fbb0a5ca93",
          "message": "fix: keep one live copy of duplicate managed opnsense nat rules and delete the rest (merges PR #1341, addresses #1339)\n\n_compute_diff_for_kind keyed live rows by managed name in a dict, so when\nseveral rows carried the same InfraFoundry tag only the last was compared,\nupdated or deleted. The others stayed on the box unreported.\n\nThe diff now groups live rows per name, keeps the first copy whose fields\nmatch the desired rule (else the first copy) and plans the other copies as\ndeletes. add_only and locked rules leave the extra copies alone and warn.\nDuplicate deletes of a still-desired rule get a uuid-based outcome name so\nthe kept rule's on_destroy handlers do not fire, and destroy now removes\nevery copy.\n\nAddresses #1339\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-09T15:11:14Z",
          "tree_id": "6d9823d02febbc4b8686a572f0003329ab501e30",
          "url": "https://github.com/endavis/infrafoundry/commit/69024f41746de30f3255bbcc11af15fbb0a5ca93"
        },
        "date": 1794237119552,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9929.68447104992,
            "unit": "iter/sec",
            "range": "stddev: 0.000015859444974488952",
            "extra": "mean: 100.70813457522326 usec\nrounds: 10522"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "021ba2fe6a6ebfb8d65a09d89091fbe4d21fd470",
          "message": "fix: keep migrated kea dhcp names unique, non-empty and clear of env names (merges PR #1342, addresses #1340)\n\n* fix: keep migrated kea dhcp names unique, non-empty and clear of env names\n\nKea config migrate synthesized names from description and hostname without\nchecking them, so empty slugs and same-type collisions were emitted as is.\nNames are now assigned across all four kea types with the #1338 helpers:\nnames reserved by other opnsense types are avoided, collisions get -2, -3\nsuffixes, empty slugs fall back to the identity or an indexed name, and\nentries already in the env keep their names on a re-run.\n\nAddresses #1340\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* fix: match kea reservations by mac or duid and ip when migrating names\n\nKea allows one MAC (or DUID) to be reserved in several subnets, one\nreservation per subnet with its own IP. Pinning existing names by MAC alone\nkept only the first live reservation's name and renamed the others on every\nre-run of config migrate. The identity is now the (MAC, IP) pair for DHCPv4\nand the (DUID, IP) pair for DHCPv6, falling back to the MAC or DUID alone when\neither side has no IP.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-09T15:20:07Z",
          "tree_id": "0c2875e2777a0d90a1ee246fb7b7bfbf54db0e56",
          "url": "https://github.com/endavis/infrafoundry/commit/021ba2fe6a6ebfb8d65a09d89091fbe4d21fd470"
        },
        "date": 1794237650042,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7546.613790101841,
            "unit": "iter/sec",
            "range": "stddev: 0.00001915070759718376",
            "extra": "mean: 132.50976236674555 usec\nrounds: 8349"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "4a9d3defd413ae315be9c2a383c2c2787708d139",
          "message": "refactor: resolve virtual ip secrets through the shared opnsense helper (merges PR #1343, addresses #1321)\n\nVirtualIPManager._resolve_and_parse now calls\n_secrets.resolve_resource_secrets instead of carrying its own copy of the\nenv-secrets loading and SecretResolver setup. The virtual IP tests patch\nthe ConfigManager the helper uses; no assertion changed.\n\nNo other direct-API manager had an inline copy.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-09T15:32:04Z",
          "tree_id": "d3b4ef11777f774c5201708f58c46aa22e35b172",
          "url": "https://github.com/endavis/infrafoundry/commit/4a9d3defd413ae315be9c2a383c2c2787708d139"
        },
        "date": 1794238375612,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 15855.221087877495,
            "unit": "iter/sec",
            "range": "stddev: 0.00001971532874353035",
            "extra": "mean: 63.07070676955586 usec\nrounds: 17106"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "285b44237c273050098bfefe083af7322438eb9e",
          "message": "feat: support a client cert_ref on opnsense openvpn.instances (merges PR #1344, addresses #1320)\n\nopenvpn.instances gains an optional cert_ref naming a trust.certs\nresource. It resolves to the live certificate refid through the new\ncert_refids_by_name (which shares its lookup with ca_refids_by_name) and\nis sent as the wire cert. Omitted, cert is neither sent nor compared, and\nthe trust.certs search runs only when an instance sets cert_ref.\n\nA pending certificate is an add plus a warning at plan; an unresolved\ncert_ref at apply raises before any write. The validator requires\ncert_ref to name a declared trust.certs entry. The manager declares the\ntuple SIBLING_RESOURCE_TYPE (\"trust.cas\", \"trust.certs\"); the runner\nalready accepted a tuple, so it is unchanged. Dependencies and the\nendpoint registry list trust.certs and trust/cert/search.\n\nVerified live on a test firewall; ADR-0014 and the coverage doc record\nthe results.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-10T09:54:38Z",
          "tree_id": "d4fe537e90d3c16a7693af330fbab1f9563a72d8",
          "url": "https://github.com/endavis/infrafoundry/commit/285b44237c273050098bfefe083af7322438eb9e"
        },
        "date": 1794304517415,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7789.973821513324,
            "unit": "iter/sec",
            "range": "stddev: 0.00000921138901553702",
            "extra": "mean: 128.3701361406802 usec\nrounds: 8359"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "ad00509415329ee276a6094bb2de13d58446d2b2",
          "message": "feat: add openvpn.static_keys and tls_key_ref for opnsense openvpn instances (merges PR #1345, addresses #1319)\n\nAdd a list-shape, managed-set direct-API type opnsense.openvpn.static_keys\nover openvpn/instances/*StaticKey. Identity is the description; mode\n(auth, crypt, crypt-v2) is required; key must be a secret:// URI and is\nnever logged, put in an error or shown in a repr. key is compared on its\nBEGIN..END block only, so the '#' header genKey writes causes no drift,\nand only when the box returns it; update_key forces a re-send otherwise.\nA managed key that a live instance still references is kept with a\nwarning. Static keys share the openvpn_reconfigure hook.\n\nopenvpn.instances gains an optional tls_key_ref, resolved to the static\nkey's uuid and sent as tls_key; omitted, tls_key is neither sent nor\ncompared. Static keys apply before instances, and instances delete first.\n\nVerified live on a test firewall; ADR-0014, ADR-0018 and the coverage doc\nrecord the results.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-10T10:21:28Z",
          "tree_id": "f864291000bde0a7269d9e8eb41aa3c65a962d74",
          "url": "https://github.com/endavis/infrafoundry/commit/ad00509415329ee276a6094bb2de13d58446d2b2"
        },
        "date": 1794306126946,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 15638.33571935314,
            "unit": "iter/sec",
            "range": "stddev: 0.00001688060659838726",
            "extra": "mean: 63.94542347383266 usec\nrounds: 17151"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "db71ee4959e0f35c6bf22539df27d0fccbdac18f",
          "message": "feat: manage opnsense firewall categories (merges PR #1346, addresses #1286)\n\nAdd firewall.categories, a list-shape, managed-set direct-API type over\nfirewall/category/*Item, with a validator, a config migrate extractor and\ndocs. Identity is the wire name (config.name, default the resource name);\nauto and color are compared, color without '#' and lowercase, which is\nhow the box stores it.\n\nThe provider's own infrafoundry marker category is dropped from every\ndiff, export and resource-id lookup, so it is never deleted or reported,\nand a resource may not use that name.\n\nRules and aliases reference categories by uuid, so only delete order\nmatters: the type is registered after rules, NAT and aliases and deletes\nafter them without a split phase. A category the box reports in use\n(HTTP 500, errorTitle \"... in use by:\") is kept with a warning, stays\nmanaged and is retried; any other delete failure raises.\n\nVerified live on a test firewall; ADR-0014, ADR-0018 and the coverage\ndoc record the results.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-10T10:58:24Z",
          "tree_id": "a3d8a846dc55b36c143b868b715b2f06ba046095",
          "url": "https://github.com/endavis/infrafoundry/commit/db71ee4959e0f35c6bf22539df27d0fccbdac18f"
        },
        "date": 1794308342457,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12672.186250532633,
            "unit": "iter/sec",
            "range": "stddev: 0.000022002043448293524",
            "extra": "mean: 78.91298156685224 usec\nrounds: 13888"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "05fc2438a836b0203ff54c99b0871d8cda205edb",
          "message": "feat: manage the opnsense os-tailscale plugin (settings, auth, subnets) (merges PR #1347, addresses #787)\n\nAdd three direct-API types for the os-tailscale plugin, all plugin-kind\nendpoints under tailscale/*:\n\n- tailscale.settings: singleton; snake_case YAML mapped to the wire, only\n  declared fields compared, enable_snat inverting disableSNAT. The write\n  drops the nested subnets node so the subnet list is never clobbered;\n  use_exit_node is checked against the live offers.\n- tailscale.auth: singleton; pre_auth_key must be a secret:// URI (a literal\n  is a validator error). The live key is echoed by the box and compared;\n  update_pre_auth_key forces a re-send. The write never echoes the live key,\n  and the key is never logged, raised or shown (plan shows [REDACTED]).\n- tailscale.subnets: managed-set list keyed by the normalized CIDR, with\n  description compared; IPv4 and IPv6 share the subnet4 envelope.\n\nThe three share a tailscale_reconfigure finalization hook, run after\nsystem.firmware, tolerate a missing plugin at plan with a warning, and\nhave config migrate extractors (auth writes only a secret placeholder).\n\nVerified live on a test firewall with the plugin installed for the test,\nTailscale disabled and a throwaway key; ADR-0014, ADR-0018 and the\ncoverage doc record the results.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-10T11:34:51Z",
          "tree_id": "7af43e93fadbe79bac849159abc7dbfbc32635d4",
          "url": "https://github.com/endavis/infrafoundry/commit/05fc2438a836b0203ff54c99b0871d8cda205edb"
        },
        "date": 1794310532585,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 14835.818872103622,
            "unit": "iter/sec",
            "range": "stddev: 0.000022740625585907413",
            "extra": "mean: 67.40443575247065 usec\nrounds: 16273"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "5967285fc44491ddb82dc3d017ff1c6193dd0855",
          "message": "feat: add tailscale control-plane provider wrapping the official terraform provider (merges PR #1348, addresses #870)\n\nAdd a `tailscale` provider that generates Terraform for the official\ntailscale/tailscale provider (pinned ~> 0.29.3) and manages a tailnet's\ncontrol plane: acl, tailnet_key, device_subnet_routes, device_tags,\ndns_nameservers, dns_preferences and dns_search_paths.\n\n- Credentials (OAuth client or API key) come from\n  provider_settings.tailscale; secret:// URIs are resolved and reach\n  Terraform only as sensitive TF_VAR_* variables, never in .tf files.\n  build_terraform_env_vars gains a keyword-only resolve_secret_uris flag.\n- acl takes a structured `policy` or verbatim `hujson`, imports with\n  `import_id: acl`; overwrite and reset-on-destroy are opt-in.\n- tailnet_key exposes the key as a sensitive output; under OAuth a key\n  without tags is an error, a tag missing from tagOwners a warning.\n- device_subnet_routes and device_tags look a device up by hostname or\n  name (data source, node_id) or take a raw device_id.\n- Validators for naming, ACL, keys, device references, DNS and\n  credentials; ADR-0020 and a provider guide.\n\nLive-tested on a throwaway tailnet: every type applied, re-planned clean\nand destroyed; a test firewall joined with a minted key through the\nopnsense.tailscale types and its route was approved.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-10T12:27:32Z",
          "tree_id": "3a647caa9fd9724dc759b257d18d7fb8306b81d8",
          "url": "https://github.com/endavis/infrafoundry/commit/5967285fc44491ddb82dc3d017ff1c6193dd0855"
        },
        "date": 1794313695375,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7743.673116738691,
            "unit": "iter/sec",
            "range": "stddev: 0.000009499361289255129",
            "extra": "mean: 129.13768245697307 usec\nrounds: 8254"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "88ce6855d253134bd6786961038ed62428f3eff6",
          "message": "fix: let tailscale device_tags opt out of clearing tags on destroy (merges PR #1350, addresses #1349)\n\nA node that joined with a tagged auth key cannot be untagged: the\nTailscale API answers \"tagged nodes cannot be untagged without reauth\n(400)\", so `infra destroy -P tailscale` stopped at tailscale_device_tags.\n\ndevice_tags now accepts an opt-in `keep_tags_on_destroy: true`. Destroy\nthen removes that resource from Terraform state before `terraform\ndestroy`, so the device keeps its tags and the destroy completes.\nWithout the field nothing changes.\n\n- ProviderBase.get_state_addresses_kept_on_destroy: additive hook,\n  default []; the tailscale provider returns the opted-in device_tags\n  addresses.\n- TerraformRunner.forget_kept_on_destroy: inits, lists state and runs\n  `state rm` on each returned address in state; a failed init or\n  state rm raises before destroy. A provider without the hook, or one\n  returning no list, keeps nothing.\n- DestroyOrchestrator calls it through the new ForgetsKeptOnDestroy\n  protocol just before runner.destroy, with the filtered resources.\n- The validator requires the field to be a boolean; docs, the\n  implementing-providers guide and ADR-0020 describe it.\n\nVerified live: with the field set, destroy printed the \"Keeping ...\"\nline, completed, and the node kept its tag.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-10T14:33:52Z",
          "tree_id": "c56909eb28e68179da882d54c7cb527898f2bd6f",
          "url": "https://github.com/endavis/infrafoundry/commit/88ce6855d253134bd6786961038ed62428f3eff6"
        },
        "date": 1794321272956,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 16122.669687341182,
            "unit": "iter/sec",
            "range": "stddev: 0.00001563092206132753",
            "extra": "mean: 62.024467373735035 usec\nrounds: 17348"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "6bf753db3383cf7cecc527a6b005f04f48fbc884",
          "message": "docs: troubleshoot os-tailscale nodes that stay logged out after the auth key is set (merges PR #1352, addresses #1351)\n\nAdd a \"Node stays logged out after the key is set\" section to the\nTailscale part of the OPNsense coverage page (#1351). The os-tailscale\nplugin passes --auth-key only when tailscaled.state exists and holds no\nprofile, so a missing state file skips the key on the first start, and\na stale profile left after a plugin removal or a deleted node skips it\nfor good. The section gives the status check, the second apply or\nreconfigure, and the SSH reset of the state file.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-10T14:46:09Z",
          "tree_id": "b61a09309cd106a7c028bc89fe7d8a82a12178e9",
          "url": "https://github.com/endavis/infrafoundry/commit/6bf753db3383cf7cecc527a6b005f04f48fbc884"
        },
        "date": 1794322009122,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 14507.526182091036,
            "unit": "iter/sec",
            "range": "stddev: 0.00001702327602432288",
            "extra": "mean: 68.92973946409005 usec\nrounds: 15898"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "f47d8aec67a05cd49ebb063556a49a17ce2fc7e2",
          "message": "docs: link the upstream os-tailscale auth-key report from the troubleshooting section (merges PR #1355, addresses #1354)\n\nPoint the \"Node stays logged out after the key is set\" section at the\nupstream os-tailscale report, so readers can follow the fix and drop\nthe recovery steps once a plugin release ships it (#1354).\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-10T14:55:48Z",
          "tree_id": "9badaf7ff8b60bf29c0b6dc821e0cfbc59429d87",
          "url": "https://github.com/endavis/infrafoundry/commit/f47d8aec67a05cd49ebb063556a49a17ce2fc7e2"
        },
        "date": 1794322592589,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7851.536163827301,
            "unit": "iter/sec",
            "range": "stddev: 0.00000904485550308424",
            "extra": "mean: 127.36361129011742 usec\nrounds: 8379"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "b5bcf94125735de6a89f02c2fee9659d09cff54c",
          "message": "fix: parse terraform plans with a pending import (merges PR #1356, addresses #1353)\n\nWith an import pending, Terraform prints \"Plan: N to import, A to add,\nC to change, D to destroy.\" The runner's regex required \"to add\" right\nafter \"Plan:\", so extract_plan_summary returned \"Unable to parse plan\noutput\" and parse_plan_for_drift reported no changes at all, even when\nthe plan added and changed resources (#1353).\n\n- One module-level regex accepts the optional \"N to import, \" part; the\n  installed Terraform (v1.13.5) has only these two summary formats.\n- The summary lists non-zero counts in Terraform's order, import first.\n- DriftInfo gains to_import (NotRequired, additive); has_changes counts\n  a pending import, since apply would perform it.\n- parse_plan_for_drift strips ANSI colour codes before matching, as\n  extract_plan_summary already did: real terraform output is coloured,\n  so without it the drift counts were still unparsable.\n- The tailscale guide's note describing the symptom is removed.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-10T15:48:10Z",
          "tree_id": "f786a92a992c824deec1bbea1a96e74cfe18ee68",
          "url": "https://github.com/endavis/infrafoundry/commit/b5bcf94125735de6a89f02c2fee9659d09cff54c"
        },
        "date": 1794325731748,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9820.773143460705,
            "unit": "iter/sec",
            "range": "stddev: 0.000006697823397866848",
            "extra": "mean: 101.82497705548404 usec\nrounds: 10460"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "3a5087be023dd91a0df11a9f3cfd8b557cc7402c",
          "message": "perf: parse config yaml with libyaml when available (merges PR #1357, addresses #243)\n\nProfiling config loading showed ~94% of the time in PyYAML's pure-Python\nparser; only the requested environment is read, no file is parsed twice,\nand glob() is negligible, so the lazy loading and glob caching #243 first\nproposed would save nothing. The issue was re-scoped to the parser.\n\n- New core/config/yaml_loader.load_config_yaml parses with\n  yaml.CSafeLoader when PyYAML has libyaml, else yaml.SafeLoader. The\n  choice is made per call so tests can simulate a build without libyaml.\n- The eight parse sites under core/config/ (sops, provider- and\n  resource-centric loaders, package loader, blueprint resolver,\n  inventory generator) use it. core/secrets is unchanged.\n- Callers still get yaml.YAMLError; libyaml's error text has no source\n  snippet or caret but keeps line and column.\n- New config-loading benchmark (20 envs, 250 resources): mean 62.96 ms\n  -> 11.48 ms against the saved baseline.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-10T17:12:53Z",
          "tree_id": "0a3c434f7225770888b386c56405641be9207809",
          "url": "https://github.com/endavis/infrafoundry/commit/3a5087be023dd91a0df11a9f3cfd8b557cc7402c"
        },
        "date": 1794330816421,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 65.99803111230324,
            "unit": "iter/sec",
            "range": "stddev: 0.00025157906213473967",
            "extra": "mean: 15.151967159420028 msec\nrounds: 69"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10558.443651287242,
            "unit": "iter/sec",
            "range": "stddev: 0.000026019468107006485",
            "extra": "mean: 94.71092833630685 usec\nrounds: 10940"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "6acf0252e0d4d6c97e08717663d6d9529cbcb62e",
          "message": "perf: configure sqlalchemy connection pooling for non-sqlite state backends (merges PR #1358, addresses #239)\n\nAddresses #239\n\nAdd build_engine_kwargs, which returns pool_size, max_overflow,\npool_recycle and pool_pre_ping for non-SQLite connection strings and\nnothing for SQLite. StateManager passes them to create_engine. Values\ncome from INFRAFOUNDRY_STATE_POOL_SIZE, INFRAFOUNDRY_STATE_MAX_OVERFLOW\nand INFRAFOUNDRY_STATE_POOL_RECYCLE; invalid values warn and fall back\nto the defaults (5, 10, 1800). Documented in the state management docs.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-11T10:34:32Z",
          "tree_id": "b20bf11fe9c09623fd6ceebe5da5d1b062779af6",
          "url": "https://github.com/endavis/infrafoundry/commit/6acf0252e0d4d6c97e08717663d6d9529cbcb62e"
        },
        "date": 1794393317119,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 62.81799096360311,
            "unit": "iter/sec",
            "range": "stddev: 0.0015917598337671218",
            "extra": "mean: 15.919006397059121 msec\nrounds: 68"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10523.481699659376,
            "unit": "iter/sec",
            "range": "stddev: 0.00002795482593820693",
            "extra": "mean: 95.02558454892053 usec\nrounds: 11106"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "a3ea8bdba15ccb678eb748f4aca1363d7f42b168",
          "message": "perf: make apply worker count configurable (merges PR #1359, addresses #240)\n\nDefault --max-workers to os.cpu_count() (4 when unknown) instead of a\nfixed 4, and read INFRAFOUNDRY_MAX_WORKERS. Precedence is flag, env var,\nCPU count, 4. Values below 1 are rejected. Orchestrator.apply and the\nrollback path use the same default.\n\ninfra destroy gets no --max-workers: it runs providers sequentially and\nhas no thread pool, so the option would be accepted and ignored.\n\nAddresses #240\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-11T10:41:06Z",
          "tree_id": "a27fdae55fe57c6cffc28a0c701eb04f06066079",
          "url": "https://github.com/endavis/infrafoundry/commit/a3ea8bdba15ccb678eb748f4aca1363d7f42b168"
        },
        "date": 1794393713760,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 85.29500793936447,
            "unit": "iter/sec",
            "range": "stddev: 0.00019504988679526803",
            "extra": "mean: 11.724015556817719 msec\nrounds: 88"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12717.498375714793,
            "unit": "iter/sec",
            "range": "stddev: 0.000008042250323773268",
            "extra": "mean: 78.63181660864922 usec\nrounds: 13463"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "8b185e326743af59ba071d965aaef8f0f21faa85",
          "message": "perf: add composite indexes to the state database (merges PR #1360, addresses #242)\n\nAdd ix_resources_env_provider_name on resources (environment, provider,\nname), matching the resource lookup by name, and\nix_deployments_env_started_at on deployments (environment, started_at),\nmatching the per-environment history query ordered by start time.\n\nThere is no migration tool and create_all skips existing tables, so a\nnew ensure_indexes() step in StateManager.initialize() creates any named\nmodel index an existing SQLite or PostgreSQL database lacks. Existing\nsingle-column indexes are kept.\n\nAddresses #242\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-11T10:53:13Z",
          "tree_id": "64826a7d2cf6277c1e931471aa7fe9fc094bd285",
          "url": "https://github.com/endavis/infrafoundry/commit/8b185e326743af59ba071d965aaef8f0f21faa85"
        },
        "date": 1794394439168,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 57.14483764733281,
            "unit": "iter/sec",
            "range": "stddev: 0.0003690121356441562",
            "extra": "mean: 17.4993934915252 msec\nrounds: 59"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7824.278706232536,
            "unit": "iter/sec",
            "range": "stddev: 0.00003692774128676077",
            "extra": "mean: 127.80730819358932 usec\nrounds: 8287"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "af4765f01b6f2aa72dba0f81a621caa3046011bb",
          "message": "perf: memoize environment and resource loads per config manager (merges PR #1361, addresses #244)\n\nOne run loaded the full resource list twice and the environment settings\n(with SOPS decryption) three times. ConfigManager now memoizes\nload_environment and get_all_resources_all_providers per instance:\n\n- results are returned as deep copies, so callers cannot mutate the cache\n- the environment key includes INFRAFOUNDRY_IAC_TOOL, which is read per call\n- a resource cache hit replays the pending package events of that load\n- errors are not cached\n- hit/miss counts are logged at debug level and exposed by cache_stats();\n  clear_cache() forces a reload and cleanup() calls it\n\nThere is no file-change invalidation: config does not change mid-run and\neach run builds a new manager.\n\nAddresses #244\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-11T11:12:57Z",
          "tree_id": "1e1907072beec65ace41cca902cd102c89f3c268",
          "url": "https://github.com/endavis/infrafoundry/commit/af4765f01b6f2aa72dba0f81a621caa3046011bb"
        },
        "date": 1794395617278,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 101.63774338764208,
            "unit": "iter/sec",
            "range": "stddev: 0.0010054055965557983",
            "extra": "mean: 9.838864644859756 msec\nrounds: 107"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 15952.781800607603,
            "unit": "iter/sec",
            "range": "stddev: 0.000006517876324813777",
            "extra": "mean: 62.68499202828139 usec\nrounds: 16684"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "86571054d710ce2537cd45d8e0eb600fb154ccf0",
          "message": "feat: manage opnsense monit settings, alerts, tests and services (merges PR #1362, addresses #791)\n\nAdd four direct-API resource types for OPNsense's core monit subsystem,\non the ADR-0016 nested paths opnsense.monit.settings (singleton) and\nopnsense.monit.alerts / tests / services (managed-set lists):\n\n- monit.settings: singleton over the general node; password,\n  httpd_password and mmonit_url accept secret:// URIs, are redacted in\n  plan output, and an undeclared secret is never echoed back on write\n- monit.alerts: identity is the recipient; events as a YAML list\n- monit.tests: identity is the wire name; type and action enums from the\n  live model (wire spelling Permisssion kept)\n- monit.services: identity is the wire name; tests[] and depends[]\n  resolve operator handles to UUIDs, depends in the same apply ordered\n  topologically; per-type path requirements; services delete before\n  tests and referenced rows are blocked from deletion\n- one monit_reconfigure finalization hook per apply, config migrate\n  extractors for all four, validator wiring and endpoint registry\n  entries (stock, camelCase actions)\n\nVerified live on a test firewall: export, zero-drift re-plan, destroy\nand rebuild of the stock set with one reconfigure, secret echo, and\n--add-only. Docs: coverage matrix rows and a Monit section, ADR-0014\nmonit.* section and seventh hook, ADR-0013 scope row.\n\nAddresses #791\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-11T11:54:26Z",
          "tree_id": "43f406f176d6b0f06a756e6a2a425bfabb30c806",
          "url": "https://github.com/endavis/infrafoundry/commit/86571054d710ce2537cd45d8e0eb600fb154ccf0"
        },
        "date": 1794398107729,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 59.918533681117154,
            "unit": "iter/sec",
            "range": "stddev: 0.00026970155905480604",
            "extra": "mean: 16.689326967210846 msec\nrounds: 61"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10478.369594757129,
            "unit": "iter/sec",
            "range": "stddev: 0.000026470128645919955",
            "extra": "mean: 95.43469439180231 usec\nrounds: 11145"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "a1c2a8a6b9db273be9f2079290fff7b3f11eb1eb",
          "message": "chore: audit nosec and noqa suppressions in project-owned code (merges PR #1363, addresses #595)\n\nReview every bandit nosec and ruff noqa in src/, blueprints/,\ntools/opnsense-parser.py, tests/unit/ and tests/helpers/:\n\n- remove stale suppressions, measured with bandit --ignore-nosec: a\n  B108 on a NamedTemporaryFile call, two blueprint B501 lines and ten\n  test B105 lines whose names do not trigger the check\n- replace try/except/pass (B110) with contextlib.suppress in config envs\n  and the CLI welcome screen, and hoist the subprocess import in the\n  secrets commands to one module-level import\n- give every remaining suppression a reason after the ID list\n  (# nosec <ID>  # <reason>, # noqa: <CODE>  # <reason>); this also\n  clears the 37 bandit \"Test in comment\" warnings from blueprint scripts\n- add tests/unit/test_suppression_reasons.py, which fails on a bare or\n  reasonless nosec/noqa in those project-owned paths, and two behaviour\n  tests for the B110 sites\n\nTemplate-shipped files are left unchanged; their findings are reported\nupstream.\n\nAddresses #595\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-11T12:14:03Z",
          "tree_id": "a3dd85f4be522cd47f73c8ca38a0e50b209380d6",
          "url": "https://github.com/endavis/infrafoundry/commit/a1c2a8a6b9db273be9f2079290fff7b3f11eb1eb"
        },
        "date": 1794399292878,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 55.40870229675563,
            "unit": "iter/sec",
            "range": "stddev: 0.0006323272513642094",
            "extra": "mean: 18.047706561403324 msec\nrounds: 57"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9538.379446678002,
            "unit": "iter/sec",
            "range": "stddev: 0.00003315083558531205",
            "extra": "mean: 104.83961196870575 usec\nrounds: 10494"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "119abf1dfa6aaf82163ffb26f78f9f846eaa6d31",
          "message": "chore: enable ruff plw1514 and pass explicit utf-8 encoding to file i/o (merges PR #1364, addresses #687)\n\nAdd encoding=\"utf-8\" to all 191 text-mode open(), read_text() and\nwrite_text() calls ruff's PLW1514 flagged in src/, tests/,\ntools/opnsense-parser.py and one blueprint script, then enable the rule\nin the ruff select list with the same line the upstream template uses\nand drop the deferral note above preview = true.\n\nBinary-mode opens are unchanged, no call site reads a non-UTF-8 file, and\nno test assertion changed. Template-shipped tooling had no flagged sites.\n\nAddresses #687\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-11T12:23:09Z",
          "tree_id": "e8e2b2cb0df645745f5bbd8474d2cf1339d3b76e",
          "url": "https://github.com/endavis/infrafoundry/commit/119abf1dfa6aaf82163ffb26f78f9f846eaa6d31"
        },
        "date": 1794399833123,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 72.0168398341082,
            "unit": "iter/sec",
            "range": "stddev: 0.0004667266764426413",
            "extra": "mean: 13.885641223684823 msec\nrounds: 76"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12686.372295623973,
            "unit": "iter/sec",
            "range": "stddev: 0.000005440836187337358",
            "extra": "mean: 78.82474017768966 usec\nrounds: 13617"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "d59f0cd46295318526e7b2da20528b265e557dc3",
          "message": "docs: expand provider, ordering, troubleshooting and workflow docs (merges PR #1365, addresses #191)\n\n- add an OPNsense provider page: credentials, the ADR-0016 nested YAML\n  schema, the resource type catalog linked to the coverage document,\n  unsupported types, apply order and managed-set deletes, --add-only,\n  config migrate, finalization hooks, validation and troubleshooting\n- complete the Kubernetes reference: Terraform resource per type,\n  KUBECONFIG and provider pins, per-type config keys from the templates,\n  the config.name naming rule, the jobs/cronjobs namespace and secret\n  data/string_data limitations, common use cases, and the Ansible\n  playbook and inventory it generates\n- add a dependency-ordering page (provider_order, per-provider\n  get_dependencies rules, depends_on, no cross-provider edges, the\n  analyze commands) and a provider_order entry in the settings reference\n- add a troubleshooting guide organised by symptom, linked to the error\n  reference, and add IF-VALIDATION-005 and IF-VALIDATION-006 there\n- add a Common Workflows section to the CLI reference\n- correct claims the code contradicts: infra plan/apply do not generate\n  or run Ansible (overview, orchestrator architecture, Ansible runner\n  guide), and analyze graph has no DOT format or cross-resource edges\n- wire the new pages into mkdocs nav and the docs index\n\nAddresses #191\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-11T14:43:17Z",
          "tree_id": "83b561b1e57f2367a08f6476546a675f3de20098",
          "url": "https://github.com/endavis/infrafoundry/commit/d59f0cd46295318526e7b2da20528b265e557dc3"
        },
        "date": 1794408245863,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 48.760725724958284,
            "unit": "iter/sec",
            "range": "stddev: 0.0006216381435369865",
            "extra": "mean: 20.508308379999107 msec\nrounds: 50"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7866.346028376117,
            "unit": "iter/sec",
            "range": "stddev: 0.000009899870891300869",
            "extra": "mean: 127.12382552111482 usec\nrounds: 8299"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "e74f766247630e396bc6149d5d2ec3b1a84a3653",
          "message": "fix: correct kubernetes job namespace, depends_on labels and secret data (merges PR #1368, addresses #1366)\n\n- jobs and cronjobs take their namespace from config.namespace (default\n  \"default\"); the templates read a namespace attribute ResourceConfig\n  does not have, so every job and cronjob landed in \"default\"\n- automatic depends_on references use the label each template declares:\n  config.name for namespaces, configmaps, deployments and services, the\n  top-level name for every other type; references no longer point at an\n  undeclared resource when name and config.name differ\n- a secret renders one data map: config.data first, then string_data as\n  plain values (string_data wins on a duplicate key); this removes the\n  duplicate data argument and the base64encode that double-encoded\n  string_data, since the provider's data field takes plain values\n\nMigration effects:\n- a job or cronjob that sets config.namespace to anything but \"default\"\n  is replaced on the next apply, moving into that namespace\n- a secret that uses string_data gets an in-place update on the next\n  apply: the stored value becomes the plain string instead of its\n  base64 text\n\nAddresses #1366\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-11T15:06:50Z",
          "tree_id": "dbd088dc687ef512ad49d1cd37d80f87b51a33ea",
          "url": "https://github.com/endavis/infrafoundry/commit/e74f766247630e396bc6149d5d2ec3b1a84a3653"
        },
        "date": 1794409658662,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 106.34744159339891,
            "unit": "iter/sec",
            "range": "stddev: 0.0007771912695335941",
            "extra": "mean: 9.403141110092026 msec\nrounds: 109"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 15817.906200559513,
            "unit": "iter/sec",
            "range": "stddev: 0.000003852432538906826",
            "extra": "mean: 63.219492347516116 usec\nrounds: 16988"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "65db0ca8b092d15d9a632205ed4ac1c5528208e4",
          "message": "fix: resolve kubernetes validator references by the object name templates create (merges PR #1371, addresses #1370)\n\nKubernetesValidator built its known-name sets from the top-level resource\nname, but namespaces, configmaps, deployments and services create their\nKubernetes object under config.name. A config whose two names differed\ngot a false missing-reference warning (or error, for env_from configmap\nrefs).\n\nMove the name rule into providers/kubernetes/names.py\n(kubernetes_object_name: config.name for those four types, falling back\nto name; name for every other type). The validator's API and local\nreference checks and KubernetesProvider._terraform_label now share it,\nso labels, references and validation follow one rule.\n\nAddresses #1370\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-11T15:25:29Z",
          "tree_id": "0ba3a6e150a1549c9752268a6bbb0621d03b619e",
          "url": "https://github.com/endavis/infrafoundry/commit/65db0ca8b092d15d9a632205ed4ac1c5528208e4"
        },
        "date": 1794410787337,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 50.1731221650574,
            "unit": "iter/sec",
            "range": "stddev: 0.0002757598611446161",
            "extra": "mean: 19.93099007692291 msec\nrounds: 52"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7218.401815744228,
            "unit": "iter/sec",
            "range": "stddev: 0.000021393967426235533",
            "extra": "mean: 138.53482052202696 usec\nrounds: 8352"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "eda9a4d316e5bc59e0324d75af685f9b7197cae1",
          "message": "chore: raise minimum python to 3.13 (merges PR #1375, addresses #1372)\n\nRaise the supported floor from 3.12 to 3.13 in all seven settings the\npython-version-bump skill names (requires-python, ruff target-version,\nmypy python_version, pyright pythonVersion, .python-version,\n.github/python-versions.json oldest, classifiers), regenerate uv.lock,\napply the ruff UP rewrites the new target reports, and update prose that\nstates the supported range. ADRs and historical records are unchanged.\n\npynetappfoundry, which the planned native ONTAP provider (#1373) will use,\nrequires Python 3.13.\n\nBREAKING CHANGE: Python 3.12 is no longer supported; 3.12 users stay on\nthe last release that supports it.\n\nAddresses #1372\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-12T11:56:54Z",
          "tree_id": "770b31e0ca5f9c243a111abb8ede20de469e4a97",
          "url": "https://github.com/endavis/infrafoundry/commit/eda9a4d316e5bc59e0324d75af685f9b7197cae1"
        },
        "date": 1794484663069,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 106.4845654107364,
            "unit": "iter/sec",
            "range": "stddev: 0.0005020374940307082",
            "extra": "mean: 9.391032363636562 msec\nrounds: 110"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 16621.33070711777,
            "unit": "iter/sec",
            "range": "stddev: 0.000006306503245892023",
            "extra": "mean: 60.163654620731954 usec\nrounds: 17876"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "2f0bbcf807d3176edbbe77ab0c75224da314e291",
          "message": "chore: remove dead nosec suppressions and add missing reasons (merges PR #1381, addresses #1380)\n\nThe template's new suppression guards (adopted in the #1376 sync) flag\nsuppressions in this repository's own code:\n\n- drop B603/B607 from nosec comments in src/ and project tests: both IDs\n  are in [tool.bandit] skips, so the suppressions were dead; the reason\n  text stays as a plain comment\n- drop nosec markers from project test files, which bandit excludes\n- give the three local nosec suppressions in tools/doit/install_tools.py\n  a reason\n- delete tools/pyproject_template/migrate_existing_project.py, which the\n  template no longer ships and nothing references\n\nTemplate-layer files are left to the sync, whose updated copies already\npass the guards. doit check and doit security pass.\n\nAddresses #1380\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-12T13:31:58Z",
          "tree_id": "f5b2f38af78ab057e8bf7f41e6d17017dc94279a",
          "url": "https://github.com/endavis/infrafoundry/commit/2f0bbcf807d3176edbbe77ab0c75224da314e291"
        },
        "date": 1794490362081,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 69.71780405475953,
            "unit": "iter/sec",
            "range": "stddev: 0.0007114525353886219",
            "extra": "mean: 14.343538405405809 msec\nrounds: 74"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12860.201005266388,
            "unit": "iter/sec",
            "range": "stddev: 0.000007700891948540381",
            "extra": "mean: 77.75928226864335 usec\nrounds: 13682"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "7514e3ef4cff0d8c46977e2c65633d3686379091",
          "message": "chore: synchronize with pyproject-template ef82475 (merges PR #1382, addresses #1376)\n\nSyncs the following template improvements (dbe9500...ef82475):\n- endavis/pyproject-template#1213 (keep a merged worktree while anything is mounted inside it)\n- endavis/pyproject-template#1215 (changelog rule depends on update_changelog_on_bump)\n- endavis/pyproject-template#1217 (reject closing keywords in commit messages)\n- endavis/pyproject-template#1219 (Codecov upload opt-in via CODECOV_ENABLED, OIDC auth)\n- endavis/pyproject-template#1222 (Dependabot rebases its own PRs)\n- endavis/pyproject-template#1223, #1232 (group dependabot updates and type stubs)\n- endavis/pyproject-template#1230 (doit issue types feat/fix; title prefix must match --type)\n- endavis/pyproject-template#1237 (document the heredoc mv-plus-pipe false positive)\n- endavis/pyproject-template#1239 (project rebuildable names for pr_merge worktree removal, ADR-9031)\n- endavis/pyproject-template#1243 (shared pre-commit hook cache; .envrc edited by the repo admin)\n- endavis/pyproject-template#1244 (own block reason for unresolvable write targets)\n- endavis/pyproject-template#1246, #1247 (nosec/noqa reason guards)\n- endavis/pyproject-template#1248 (number ADR headings in bodies; add new ADRs to index and nav)\n- endavis/pyproject-template#1250 (anchor bandit exclude_dirs entries)\n- endavis/pyproject-template#1252 (keep the checkout revision out of hook pathspec checks)\n- dev-dependency floor bumps\n\nKept local: Linux-only CI (ADR-0001), so ci.yml keeps ubuntu-latest and\ntest_ci_workflow.py takes only the Codecov tests; ANN401 stays ignored\nproject-wide, so tools/doit/github.py keeps no noqa; AGENTS.md keeps its\nown Breaking Changes section. Local --type=feature/bug mentions updated\nto feat/fix.\n\nBREAKING CHANGE: doit issue --type=feature and --type=bug now exit 1;\nuse --type=feat and --type=fix, with a title that starts with the same\ntype.\n\nAddresses #1376\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-12T13:40:42Z",
          "tree_id": "63e82fdb287a396800a0a65843a751b11cbcfeb9",
          "url": "https://github.com/endavis/infrafoundry/commit/7514e3ef4cff0d8c46977e2c65633d3686379091"
        },
        "date": 1794490891475,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 87.6302430007759,
            "unit": "iter/sec",
            "range": "stddev: 0.0008930661383850029",
            "extra": "mean: 11.411585381443546 msec\nrounds: 97"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 14710.330152235825,
            "unit": "iter/sec",
            "range": "stddev: 0.000003885966486753041",
            "extra": "mean: 67.9794395945634 usec\nrounds: 15785"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "678bb15da389d33a5906f0bc0c9ee429dd48a2d5",
          "message": "feat: show the proxmox 9.2 sdn dry-run in infra plan (merges PR #1386, addresses #1374)\n\ninfra plan now calls GET /cluster/sdn/dry-run on each online node when\nthe run manages SDN zones or vnets, and prints each node's\ninterfaces-diff and frr-diff, or \"no pending SDN changes\".\n\n- New optional provider hook ProviderBase.get_plan_notes(resources),\n  default [], printed by PlanOrchestrator after a provider's runners\n  plan (not on --dry-run) through the guarded provider_plan_notes\n  helper, with console markup off.\n- New service module providers/proxmox/sdn_dry_run.py: version gate\n  (GET version, skip below 9.2), per-node dry-run, 404/501 on the first\n  call treated as \"endpoint not available\" when the version cannot be\n  parsed, offline nodes and per-node API errors reported without\n  stopping the rest.\n- At plan time this run has staged nothing, so every diff is labelled as\n  pending before the run and pushed by the next SDN apply.\n- The check never fails the plan: missing credentials or API errors\n  become a single skip line.\n\nThe optional apply-time dry-run is left out: before terraform apply it\nwould repeat the plan output, and showing it between staging and the\napplier needs a two-phase Terraform apply.\n\nAddresses #1374\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-12T17:03:49Z",
          "tree_id": "f1097631a2d698b35e2a3d14deb4e1e00dd4f8e5",
          "url": "https://github.com/endavis/infrafoundry/commit/678bb15da389d33a5906f0bc0c9ee429dd48a2d5"
        },
        "date": 1794503095929,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 61.08325338238258,
            "unit": "iter/sec",
            "range": "stddev: 0.00043460005632259887",
            "extra": "mean: 16.371099190476592 msec\nrounds: 63"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10901.164639088276,
            "unit": "iter/sec",
            "range": "stddev: 0.0000057275224894141106",
            "extra": "mean: 91.73331777912084 usec\nrounds: 11851"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "46b6b607fa7379f35e512283fb2f713059d40529",
          "message": "fix: render kubernetes secret data as base64 binary_data (merges PR #1387, addresses #1369)\n\nA secrets resource's config.data went straight into the provider's\nkubernetes_secret.data argument, which takes plain values and encodes\nthem itself, so base64 input (the Kubernetes manifest convention) was\nstored still encoded.\n\n- config.data now takes base64 and renders to binary_data;\n  config.string_data stays plain and renders to data. string_data still\n  wins on a duplicate key, and a key is never set on both arguments.\n- The Kubernetes validator rejects a config.data value that is not\n  strict base64, naming the secret and key.\n- docs/providers/kubernetes.md states the encoding of each field and\n  notes the effect on existing secrets: plain text in data now fails\n  validation (move it to string_data), and base64 text in data changes\n  its stored value to the decoded content on the next apply.\n\nAddresses #1369\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-12T18:23:10Z",
          "tree_id": "45ddb34a4a6507f0e31db84617af646e33f3b8b8",
          "url": "https://github.com/endavis/infrafoundry/commit/46b6b607fa7379f35e512283fb2f713059d40529"
        },
        "date": 1794507858781,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 59.530249165522356,
            "unit": "iter/sec",
            "range": "stddev: 0.00015212253833017214",
            "extra": "mean: 16.79818267213237 msec\nrounds: 61"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10796.995587719923,
            "unit": "iter/sec",
            "range": "stddev: 0.000006982763349954825",
            "extra": "mean: 92.61835775290679 usec\nrounds: 12176"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "b05ee64ed2c1b1a2b9498502276c9929073abffd",
          "message": "chore: reconcile error catalog, cli help examples and the runner test (merges PR #1388, addresses #1367)\n\n- Add IF-STATE-005 \"Package Move Rollback Failed\" to ERROR_CATALOG and\n  map PackageMoveRollbackError to it, matching docs/reference/errors.md.\n- Error suggestions now name real commands: config doctor (was config\n  validate), infra analyze ... (was a top-level analyze), config create\n  (was config new --env), infra drift detect (infra drift is a group),\n  state prune after state backup (was state reset).\n- config migrate help and the CLI reference use the registered\n  interfaces.vlans component key instead of vlans.\n- test_plan_orchestrator_runs_runners_in_priority_order now gives its\n  runners real is_iac_runner values and asserts the Ansible runner is\n  neither generated nor planned (approved on #1367). Ansible stays out\n  of infra plan/apply and runs through blueprint event scripts, as the\n  runner docs already state.\n- New guard tests: the IF-* codes in errors.md equal ERROR_CATALOG, and\n  every foundry command named in a suggestion resolves in the CLI.\n\nAddresses #1367\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-12T18:46:15Z",
          "tree_id": "161e1831a537edf90ab16563821e2a61501eeca3",
          "url": "https://github.com/endavis/infrafoundry/commit/b05ee64ed2c1b1a2b9498502276c9929073abffd"
        },
        "date": 1794509241943,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 97.4057919115745,
            "unit": "iter/sec",
            "range": "stddev: 0.0005610482308944776",
            "extra": "mean: 10.266329962265544 msec\nrounds: 106"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 16674.84595581242,
            "unit": "iter/sec",
            "range": "stddev: 0.0000028048074484856516",
            "extra": "mean: 59.970569002553574 usec\nrounds: 16782"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "49699333+dependabot[bot]@users.noreply.github.com",
            "name": "dependabot[bot]",
            "username": "dependabot[bot]"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "0c43963e6de193f1fac5b8753e4b4f8ff32bed55",
          "message": "chore(deps): bump cyclonedx-bom from 7.6.0 to 8.0.1 (merges PR #1385)\n\nBumps [cyclonedx-bom](https://github.com/CycloneDX/cyclonedx-python) from 7.6.0 to 8.0.1.\n- [Release notes](https://github.com/CycloneDX/cyclonedx-python/releases)\n- [Changelog](https://github.com/CycloneDX/cyclonedx-python/blob/main/CHANGELOG.md)\n- [Commits](https://github.com/CycloneDX/cyclonedx-python/compare/v7.6.0...v8.0.1)\n\n---\nupdated-dependencies:\n- dependency-name: cyclonedx-bom\n  dependency-version: 8.0.1\n  dependency-type: direct:production\n  update-type: version-update:semver-major\n...\n\nSigned-off-by: dependabot[bot] <support@github.com>\nCo-authored-by: dependabot[bot] <49699333+dependabot[bot]@users.noreply.github.com>",
          "timestamp": "2026-11-13T09:33:06Z",
          "tree_id": "4baa55a08ff7226d93c920b37ed9a629e42ea9bd",
          "url": "https://github.com/endavis/infrafoundry/commit/0c43963e6de193f1fac5b8753e4b4f8ff32bed55"
        },
        "date": 1794562436805,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 75.05195031874273,
            "unit": "iter/sec",
            "range": "stddev: 0.0005614338205800325",
            "extra": "mean: 13.324104113924271 msec\nrounds: 79"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13623.206143465271,
            "unit": "iter/sec",
            "range": "stddev: 0.000004425996757064141",
            "extra": "mean: 73.40415974544115 usec\nrounds: 15556"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "49699333+dependabot[bot]@users.noreply.github.com",
            "name": "dependabot[bot]",
            "username": "dependabot[bot]"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "6b69a9cf01fdcead5eb8182398221633cfeeb12f",
          "message": "chore(deps): bump pymdown-extensions from 12.3 to 13.0 (merges PR #1396)\n\nBumps [pymdown-extensions](https://github.com/facelessuser/pymdown-extensions) from 12.3 to 13.0.\n- [Release notes](https://github.com/facelessuser/pymdown-extensions/releases)\n- [Commits](https://github.com/facelessuser/pymdown-extensions/compare/12.3...13.0)\n\n---\nupdated-dependencies:\n- dependency-name: pymdown-extensions\n  dependency-version: '13.0'\n  dependency-type: direct:production\n  update-type: version-update:semver-major\n...\n\nSigned-off-by: dependabot[bot] <support@github.com>\nCo-authored-by: dependabot[bot] <49699333+dependabot[bot]@users.noreply.github.com>",
          "timestamp": "2026-11-16T10:35:13Z",
          "tree_id": "e6f4121f05630341270abfdcf8bdda62c586745d",
          "url": "https://github.com/endavis/infrafoundry/commit/6b69a9cf01fdcead5eb8182398221633cfeeb12f"
        },
        "date": 1794825366176,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 75.64868213474692,
            "unit": "iter/sec",
            "range": "stddev: 0.0005680998142802723",
            "extra": "mean: 13.219000936708724 msec\nrounds: 79"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 14292.586601402943,
            "unit": "iter/sec",
            "range": "stddev: 0.0000051158935322863414",
            "extra": "mean: 69.96634184478835 usec\nrounds: 15861"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "13c8456b69b9465613f1d7b5d20ea02705065ced",
          "message": "feat: add an aws provider for ec2 instances, security groups and ebs volumes (merges PR #1398, addresses #1397)\n\nAdd an `aws` provider generating hashicorp/aws (~> 6.0) Terraform for\nsecurity_group (with per-rule resources), instance and ebs_volume.\n\n- Credentials come from the standard AWS chain; provider settings accept\n  region and profile only and reject key material.\n- Instances: AMI by ID or SSM public parameter (ignore_changes on ami by\n  default), IPv6-only support, IMDSv2 required and encrypted gp3 root by\n  default, cloud-init and Tailscale join as on OCI.\n- EBS volumes are prevent_destroy by default and are forgotten from\n  state, not deleted, on infra destroy.\n- import_id on every type, plus per-rule and attachment import ids, to\n  adopt existing resources.\n- Config validation without network calls (no boto3).\n- ADR-0021 and docs/providers/aws.md.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-16T11:02:58Z",
          "tree_id": "ec993a6e6ed17d0ec3f48eacb921a1e00aeb9bd4",
          "url": "https://github.com/endavis/infrafoundry/commit/13c8456b69b9465613f1d7b5d20ea02705065ced"
        },
        "date": 1794827047625,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 61.55669410513246,
            "unit": "iter/sec",
            "range": "stddev: 0.00047138847353393916",
            "extra": "mean: 16.24518688888821 msec\nrounds: 63"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 11043.110055570727,
            "unit": "iter/sec",
            "range": "stddev: 0.00000720641210601081",
            "extra": "mean: 90.55420030841287 usec\nrounds: 12321"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "67a4c43ab10b9fdc6b9b15deeb9874af47def78a",
          "message": "fix: render the dns aaaa record setting for ipv6-only aws instances (merges PR #1400, addresses #1399)\n\nAn ipv6_only instance rendered private_dns_name_options with only\nhostname_type, so the AWS provider sent\nenable_resource_name_dns_aaaa_record = false, which EC2 rejects on a\nsubnet without an IPv4 CIDR. Render it as true for ipv6_only.\n\nAlso correct the documented attachment_import_id order to\n<device>:<volume-id>:<instance-id>.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-16T11:27:41Z",
          "tree_id": "f542494aec60ad89e626574dd8c7e6b2c06356fd",
          "url": "https://github.com/endavis/infrafoundry/commit/67a4c43ab10b9fdc6b9b15deeb9874af47def78a"
        },
        "date": 1794828563003,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 49.33343494442258,
            "unit": "iter/sec",
            "range": "stddev: 0.0003881167523144444",
            "extra": "mean: 20.270228520000018 msec\nrounds: 50"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7931.171342634229,
            "unit": "iter/sec",
            "range": "stddev: 0.000009199044588542422",
            "extra": "mean: 126.08478077184796 usec\nrounds: 8498"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "323435b71fdb5060e0372891ea96497d08d4c36f",
          "message": "feat: remove an instance's tailnet device when it is destroyed (merges PR #1402, addresses #1401)\n\nAfter `infra destroy` deletes an instance that has a `tailscale:` block,\ndelete its tailnet device through the Tailscale API, so a redeploy joins\nwith the bare hostname instead of `<hostname>-1`.\n\n- Runs after Terraform reports the delete (also for -r/-p/-P destroys),\n  so a failed or blocked destroy never logs a live node out.\n- Matches devices by hostname and one of the block's advertise_tags.\n- Uses the block's OAuth client (needs devices:core); auth-key mode,\n  a missing client_id_secret and `remove_on_destroy: false` skip with a\n  message. API errors only warn; secrets are never logged.\n- Not done on an apply that replaces the instance (old and new devices\n  cannot be told apart afterwards); documented.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-16T12:28:23Z",
          "tree_id": "036ca4cdccccd6854516bb6ce72ec5a5aafd258e",
          "url": "https://github.com/endavis/infrafoundry/commit/323435b71fdb5060e0372891ea96497d08d4c36f"
        },
        "date": 1794832171009,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 59.553824116531146,
            "unit": "iter/sec",
            "range": "stddev: 0.0004719672571851729",
            "extra": "mean: 16.7915329508188 msec\nrounds: 61"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10879.987611961897,
            "unit": "iter/sec",
            "range": "stddev: 0.000005215880728758747",
            "extra": "mean: 91.91186935732902 usec\nrounds: 11918"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "b5bb0b5d4bbb7ebfe21e227eb8d0f38c6b738509",
          "message": "fix: scope package event handlers to the operation's packages, resources and providers (merges PR #1406, addresses #1403)\n\nPackage-level handlers were filtered only by -p, so a resource-targeted\ndestroy (-r) or a provider-scoped apply (-P) ran handlers of unrelated\npackages.\n\n- Package loader tags package-level handlers with the package's resource\n  names and providers.\n- EventContext gains provider_filter; BaseHandler.matches_scope combines\n  package, resource and provider scoping, used by the event bus.\n- Plan, apply and destroy emit their workflow events through one helper\n  that passes target_resources, package_filter and provider_filter.\n- Whole-environment operations, environment-level and resource-owned\n  handlers are unchanged.\n\ntest_plan_orchestrator_dry_run_skips_generation now expects the new\nprovider_filter=None argument on BEFORE_PLAN/AFTER_PLAN (approved).\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-16T13:03:59Z",
          "tree_id": "771692666d23457fc3b7cb2c38fd556dc6d6ac7a",
          "url": "https://github.com/endavis/infrafoundry/commit/b5bb0b5d4bbb7ebfe21e227eb8d0f38c6b738509"
        },
        "date": 1794834302845,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 49.02993941274131,
            "unit": "iter/sec",
            "range": "stddev: 0.00035139373392340136",
            "extra": "mean: 20.395701320000654 msec\nrounds: 50"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7747.452463215172,
            "unit": "iter/sec",
            "range": "stddev: 0.000009302394927012849",
            "extra": "mean: 129.0746867758131 usec\nrounds: 8371"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "550171d69441bec465dbb40fd84dec2c1e71f377",
          "message": "fix: emit before_* events after package handlers are registered (merges PR #1407, addresses #1405)\n\nBEFORE_PLAN, BEFORE_APPLY and BEFORE_DESTROY fired before\n_load_resources registered package event handlers, so package\nbefore_* handlers never ran. Emit each event right after resources\nload, inside the try, so a load failure emits only the *_failed event.\n\nAddresses #1405\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-16T13:28:17Z",
          "tree_id": "fb502c6ef6e476bdb7c9545408d15b57d1d85688",
          "url": "https://github.com/endavis/infrafoundry/commit/550171d69441bec465dbb40fd84dec2c1e71f377"
        },
        "date": 1794835757818,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 105.15679141938956,
            "unit": "iter/sec",
            "range": "stddev: 0.00015555215984948908",
            "extra": "mean: 9.509609284404362 msec\nrounds: 109"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 16526.355974969865,
            "unit": "iter/sec",
            "range": "stddev: 0.000015469339068210643",
            "extra": "mean: 60.50940700506261 usec\nrounds: 17673"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "4b73f2537e0fcbaf673ffea36b582c2300970243",
          "message": "fix: report an outputs-only terraform plan instead of an unparsable one (merges PR #1409, addresses #1404)\n\nextract_plan_summary now recognises \"Changes to Outputs:\" and returns\n\"Output changes only\"; parse_plan_for_drift treats it as no resource\nchanges. A Plan line still takes precedence.\n\nAddresses #1404\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-16T13:38:14Z",
          "tree_id": "f3e53dc73eb3cbf544d8ec73f64f028b8222d2c7",
          "url": "https://github.com/endavis/infrafoundry/commit/4b73f2537e0fcbaf673ffea36b582c2300970243"
        },
        "date": 1794836362813,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 49.57898387236805,
            "unit": "iter/sec",
            "range": "stddev: 0.0001568342158468284",
            "extra": "mean: 20.16983652941165 msec\nrounds: 51"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7816.370596433767,
            "unit": "iter/sec",
            "range": "stddev: 0.000008729005766457333",
            "extra": "mean: 127.93661555098883 usec\nrounds: 8321"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "5cc33d947cb5a5e0c670bde37d8ad00f1e89ce9e",
          "message": "feat: manage existing hosts through a host provider (merges PR #1410, addresses #1408)\n\n* feat: manage existing hosts through a host provider\n\nAdd a host provider and HostRunner for machines no provider creates.\nApply writes an Ansible inventory and runs per-host playbooks plus\nTailscale enrollment; hosts are recorded in state so deployed, -r and\n-P work. Destroy only forgets the host and runs cleanup hooks, never\ntouching the machine. Includes docs and ADR-0022.\n\nAddresses #1408\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* fix: drop nosec markers for bandit ids already skipped in config\n\nB603 is in [tool.bandit] skips, so the security-triage guard rejects a\nnosec comment naming it.\n\nAddresses #1408\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-16T13:58:21Z",
          "tree_id": "ab6a48fa38cedcfb4d6fa00e2c6b09603fd8c9ec",
          "url": "https://github.com/endavis/infrafoundry/commit/5cc33d947cb5a5e0c670bde37d8ad00f1e89ce9e"
        },
        "date": 1794837559419,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 68.66064220801137,
            "unit": "iter/sec",
            "range": "stddev: 0.0004928871848262368",
            "extra": "mean: 14.564384599993142 msec\nrounds: 75"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13086.310739525028,
            "unit": "iter/sec",
            "range": "stddev: 0.000006772631400436543",
            "extra": "mean: 76.41573090417806 usec\nrounds: 13694"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "a4f8ef1c09abe005c9322ceb46c146c94be3de63",
          "message": "fix: generate host inventory through the orchestrator and accept the name key (merges PR #1412, addresses #1411)\n\nThe plan step calls generate_<tool_name> on a provider, but HostProvider\ndefined generate_host_ansible, so no inventory was written and apply\nrecorded hosts without running any playbook. Rename it to generate_host,\nfail HostRunner.apply when a requested host has no generated run, and\naccept name as a known host key so doctor stops warning about it.\n\nAddresses #1411\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-16T14:17:19Z",
          "tree_id": "f258d39f106eb6a4f7105710696ad8ed3fc30668",
          "url": "https://github.com/endavis/infrafoundry/commit/a4f8ef1c09abe005c9322ceb46c146c94be3de63"
        },
        "date": 1794838689314,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 58.21298516769044,
            "unit": "iter/sec",
            "range": "stddev: 0.0007073227797264725",
            "extra": "mean: 17.17829788524611 msec\nrounds: 61"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 11226.309550605112,
            "unit": "iter/sec",
            "range": "stddev: 0.000005535335275751503",
            "extra": "mean: 89.07646769334796 usec\nrounds: 12273"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "ac80ec2e803add157ddffefb2be0b937667d1016",
          "message": "fix: resolve ansible-playbook in the host runner (merges PR #1415, addresses #1413)\n\nHostRunner built its playbook command from BaseRunner.tool_path, which\nlooks up tool_name on PATH, so apply searched for a host_ansible\nexecutable and failed. Resolve ansible-playbook through one lookup that\nboth tool_path and is_available use, keeping tool_name host_ansible.\n\nAddresses #1413\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-16T14:38:49Z",
          "tree_id": "9d63cb826bab1041965f999d0ae93a4e1bda1b0b",
          "url": "https://github.com/endavis/infrafoundry/commit/ac80ec2e803add157ddffefb2be0b937667d1016"
        },
        "date": 1794839986317,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 49.05571377262973,
            "unit": "iter/sec",
            "range": "stddev: 0.0006397691838290948",
            "extra": "mean: 20.384985215686388 msec\nrounds: 51"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7823.440549209974,
            "unit": "iter/sec",
            "range": "stddev: 0.000012078796393542601",
            "extra": "mean: 127.82100071061214 usec\nrounds: 8444"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "215e9b28dc19cf7df8eb9d3894f4a6083a6f125f",
          "message": "fix: resolve the host enrollment playbook path (merges PR #1418, addresses #1416)\n\nget_host_runs built the enrollment playbook path from the relative\nansible_dir, and the runner starts ansible-playbook with that directory as\nits cwd, so the path was resolved twice and the playbook was not found.\nResolve it to an absolute path, as user playbooks already are.\n\nAddresses #1416\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-16T15:01:06Z",
          "tree_id": "cb9e70c46bcf77e5cf180d91a84d72a867943a85",
          "url": "https://github.com/endavis/infrafoundry/commit/215e9b28dc19cf7df8eb9d3894f4a6083a6f125f"
        },
        "date": 1794841323985,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 78.42040238043873,
            "unit": "iter/sec",
            "range": "stddev: 0.00033936398660125623",
            "extra": "mean: 12.751783587499688 msec\nrounds: 80"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 14242.510071450391,
            "unit": "iter/sec",
            "range": "stddev: 0.000004159976943522421",
            "extra": "mean: 70.21234283727381 usec\nrounds: 15818"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "ce94c7cf001fad21a78cc35279118a2e4fe78939",
          "message": "fix: mark resources error when an apply fails (merges PR #1419, addresses #1414)\n\nDeploymentExecutor.apply_single_provider tracks each resource as CREATING\nbefore the runner runs, and the failure handler re-raised without touching\nthose rows, so infra deployed showed them as creating until the next\nsuccessful apply. Mark the run's rows ERROR and emit RESOURCE_FAILED per\nresource before re-raising. The previous ACTIVE row stays the managed record\nbecause the resource table is append-only. A runner that returns\nsuccess: False takes the same path through raise_on_runner_failure.\n\nAddresses #1414\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-16T15:12:50Z",
          "tree_id": "91a4afb0d4d009a978a4fbdb9c98fa158d8218b8",
          "url": "https://github.com/endavis/infrafoundry/commit/ce94c7cf001fad21a78cc35279118a2e4fe78939"
        },
        "date": 1794842036919,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 74.459103423018,
            "unit": "iter/sec",
            "range": "stddev: 0.0004053166120696684",
            "extra": "mean: 13.430191259741436 msec\nrounds: 77"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13734.973170500065,
            "unit": "iter/sec",
            "range": "stddev: 0.000004036475374590509",
            "extra": "mean: 72.80684043473758 usec\nrounds: 14809"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "9cf86153ff98c1c289ec5997d21d2afb4de9173d",
          "message": "fix: plan records only resources that are not yet deployed (merges PR #1421, addresses #1417)\n\nfix: do not record already-deployed resources as planned\n\nPlanOrchestrator._track_planned_resources inserted a PLANNED row for every\nresource on every plan. The resource table is append-only and infra deployed\nshows the newest row per resource, so a no-change plan after an apply made a\ndeployed resource show as planned. Resources already managed (newest\nACTIVE/DELETED row is ACTIVE) are now skipped; only not-yet-deployed\nresources get a PLANNED row. The managed set is fetched once per provider\nand reused for the runner. Rows written by earlier plans are not rewritten.\n\nAddresses #1417\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-16T15:19:23Z",
          "tree_id": "8f62318c58a9fcf1ff40202c166feb50d3d17b0b",
          "url": "https://github.com/endavis/infrafoundry/commit/9cf86153ff98c1c289ec5997d21d2afb4de9173d"
        },
        "date": 1794842422166,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 77.11210519786876,
            "unit": "iter/sec",
            "range": "stddev: 0.00033741901661633986",
            "extra": "mean: 12.968132531643532 msec\nrounds: 79"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 14077.472542138321,
            "unit": "iter/sec",
            "range": "stddev: 0.000005323562460690715",
            "extra": "mean: 71.03547863486746 usec\nrounds: 15937"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "eb6aa83b06749689c119dc5d7e575129eb6c8591",
          "message": "fix: mark deleting resources as error when a destroy fails (merges PR #1422, addresses #1420)\n\nWhen a runner raised or reported failure during destroy, the rows recorded\nas DELETING were never updated. The destroy failure handler now marks this\nrun's rows ERROR and emits RESOURCE_FAILED per resource, best-effort so a\nstate error never masks the runner's exception. Mirrors the apply-side fix.\n\nAddresses #1420\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-16T15:24:07Z",
          "tree_id": "bad36f903af8ee97ba74d9f33a561f11bb833704",
          "url": "https://github.com/endavis/infrafoundry/commit/eb6aa83b06749689c119dc5d7e575129eb6c8591"
        },
        "date": 1794842722161,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 73.80739552523066,
            "unit": "iter/sec",
            "range": "stddev: 0.00033126469189431013",
            "extra": "mean: 13.548777773335132 msec\nrounds: 75"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12933.47063523226,
            "unit": "iter/sec",
            "range": "stddev: 0.000005692681446807226",
            "extra": "mean: 77.31876680307954 usec\nrounds: 13688"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "f5c84b9ec1abc1160367cb1f6e326f7f39aefd60",
          "message": "feat: make the k3s-cluster tailscale oauth secret references configurable (merges PR #1426, addresses #1425)\n\nThe OCI nodes of the k3s-cluster blueprint read the Tailscale OAuth client\nfrom the hard-coded tailscale.oauth_client_id/secret keys. Add the\nts_oauth_client_id_secret and ts_oauth_client_secret_secret variables,\ndefaulting to those keys, and use them for the control plane and workers.\n\nAddresses #1425\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-16T15:40:54Z",
          "tree_id": "9db87b09e2bebf6ff31c383d2f74a3a41cc1e604",
          "url": "https://github.com/endavis/infrafoundry/commit/f5c84b9ec1abc1160367cb1f6e326f7f39aefd60"
        },
        "date": 1794843726146,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 72.49887256415191,
            "unit": "iter/sec",
            "range": "stddev: 0.00032743134426614363",
            "extra": "mean: 13.793317945946434 msec\nrounds: 74"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12704.713852190667,
            "unit": "iter/sec",
            "range": "stddev: 0.000006173821739284617",
            "extra": "mean: 78.71094238203331 usec\nrounds: 13711"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "a0a17ec2f3a9c0e0c9531e53031bb70529c5f93d",
          "message": "refactor: share the failed-resource marking between apply and destroy (merges PR #1427, addresses #1424)\n\nExtract the duplicated _mark_resources_failed from DeploymentExecutor and\nDestroyOrchestrator into core.failed_resources.mark_resources_failed. The\nonly behavioural difference was the phase word in the warning log, now a\nparameter.\n\nAddresses #1424\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-16T15:52:54Z",
          "tree_id": "770b5e791bfb22f408b581426ee6e1f7d4c91632",
          "url": "https://github.com/endavis/infrafoundry/commit/a0a17ec2f3a9c0e0c9531e53031bb70529c5f93d"
        },
        "date": 1794844430564,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 58.271115862802425,
            "unit": "iter/sec",
            "range": "stddev: 0.0006649586424925137",
            "extra": "mean: 17.161160983332973 msec\nrounds: 60"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10728.227106250288,
            "unit": "iter/sec",
            "range": "stddev: 0.00000756672615333176",
            "extra": "mean: 93.21204613737136 usec\nrounds: 12116"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "ca06b9ae4376c7f641e5abff43602d59e05379c5",
          "message": "feat: add a state reconcile command for stale planned rows (merges PR #1428, addresses #1423)\n\nfeat: add state reconcile command to supersede stale planned rows\n\nPlans written before #1417 left PLANNED rows on top of ACTIVE rows, so\ninfra deployed showed deployed resources as planned. state reconcile\nappends one ACTIVE row (copying config, terraform_id and extra_data)\nfor each resource whose newest non-PLANNED row is ACTIVE and has newer\nPLANNED rows. The resources table stays append-only (ADR-0018); rows\nare written under one reconcile deployment in a single transaction and\na state_reconciled audit entry is logged. Supports --dry-run and --yes,\nrefuses while a lock is held.\n\nAddresses #1423\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-16T15:59:29Z",
          "tree_id": "fe19c35926ba8bd2164c4e2d0085ac4fe0f6806a",
          "url": "https://github.com/endavis/infrafoundry/commit/ca06b9ae4376c7f641e5abff43602d59e05379c5"
        },
        "date": 1794844831860,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 46.899269938497085,
            "unit": "iter/sec",
            "range": "stddev: 0.0013336105534493842",
            "extra": "mean: 21.3222935306111 msec\nrounds: 49"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7776.716899423814,
            "unit": "iter/sec",
            "range": "stddev: 0.000009189099842958331",
            "extra": "mean: 128.58896793248206 usec\nrounds: 8295"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "436936262fea3f588267a6d4a2d3a7290c31e3f9",
          "message": "fix: report an aborted confirmation prompt as a cancellation (merges PR #1430, addresses #1429)\n\nclick.confirm raises click.Abort at end of input. with_orchestrator only\nre-raised click.ClickException, so the Abort reached the generic handler\nand was reported as IF-GENERAL-001 Unknown Error with an empty message.\nTreat click.Abort like KeyboardInterrupt: \"Operation cancelled\", non-zero\nexit.\n\nAddresses #1429\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-16T16:10:52Z",
          "tree_id": "6dfa6d9ef982c34f699765ba6633eafe3f0d6760",
          "url": "https://github.com/endavis/infrafoundry/commit/436936262fea3f588267a6d4a2d3a7290c31e3f9"
        },
        "date": 1794845520960,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 49.51322350970776,
            "unit": "iter/sec",
            "range": "stddev: 0.00041678656213757574",
            "extra": "mean: 20.196624843137833 msec\nrounds: 51"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7932.123319694195,
            "unit": "iter/sec",
            "range": "stddev: 0.000008279438375227244",
            "extra": "mean: 126.06964865475047 usec\nrounds: 8439"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "f95b9150dc22d74539b6538e13d0489f32f264d4",
          "message": "feat: support kea dhcpv4 high availability on opnsense (merges PR #1431, addresses #1392)\n\nAdd two direct-API resource types on the kea/dhcpv4 controller:\nkea.dhcp4.ha (singleton: enabled, this_server_name, max_unacked_clients)\nand kea.dhcp4.ha_peers (managed set keyed by peer name: role, url). A new\nKeaHAValidator requires exactly one primary and one standby when HA is\nenabled and that a set this_server_name names a peer; an empty one (each\nnode falls back to its hostname, the CARP-safe choice) is reported as info.\n\nThe HA types dispatch before kea.dhcp4.subnets: saving the dhcpv4 settings\nmakes OPNsense re-run option-data auto-collect on auto_collect subnets,\nand the later subnet write restores explicitly configured options in the\nsame apply.\n\nAddresses #1392\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-16T16:36:52Z",
          "tree_id": "0dd1702a9b8402c6d9ce1ac578ed74307bfbce37",
          "url": "https://github.com/endavis/infrafoundry/commit/f95b9150dc22d74539b6538e13d0489f32f264d4"
        },
        "date": 1794847069505,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 99.02385615140064,
            "unit": "iter/sec",
            "range": "stddev: 0.00033140229231715785",
            "extra": "mean: 10.098576634614886 msec\nrounds: 104"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 16221.413609787878,
            "unit": "iter/sec",
            "range": "stddev: 0.0000031247200664741793",
            "extra": "mean: 61.64690846651043 usec\nrounds: 16890"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "acb8536e755b1430da34449e30565b31dc7df063",
          "message": "feat: warn when a kea subnet combines auto_collect with explicit options (merges PR #1434, addresses #1432)\n\nOPNsense re-runs Kea option-data auto-collect whenever the Kea DHCPv4\nsettings are saved, overwriting routers, DNS and NTP servers set\nexplicitly on a subnet with auto-collect on. Add a KeaSubnetAutoCollectValidator\nthat warns (never errors) on a kea.dhcp4.subnets entry with\nauto_collect: true and any of routers, dns_servers or ntp_servers set,\nnaming the subnet and keys and suggesting auto_collect: false.\n\nThe warning runs under infra doctor with the other OPNsense validators;\nrunning provider validation on infra plan is tracked in #1433.\n\nAddresses #1432\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-16T16:50:20Z",
          "tree_id": "4cf1362e5b9b027d7d47c801cbda0619f63344a7",
          "url": "https://github.com/endavis/infrafoundry/commit/acb8536e755b1430da34449e30565b31dc7df063"
        },
        "date": 1794847891275,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 35.1479460325181,
            "unit": "iter/sec",
            "range": "stddev: 0.003521491413783786",
            "extra": "mean: 28.45116465909053 msec\nrounds: 44"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7272.04724591144,
            "unit": "iter/sec",
            "range": "stddev: 0.000019978212213815355",
            "extra": "mean: 137.51285795925344 usec\nrounds: 8399"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "cff4f4aaf86d28aebb63a480aa6225d6d118c015",
          "message": "feat: run providers' offline validation as part of infra plan (merges PR #1436, addresses #1433)\n\ninfra plan, and so infra apply, now runs the network-free part of each\nprovider's validation before any change set is computed. Warnings are\nprinted and the plan continues; errors print the report, mark the\ndeployment failed and raise ConfigValidationError (IF-VALIDATION-007).\n\nProviders opt in through the new ValidatesOffline protocol. OPNsense,\nProxmox, OCI and host split their validate_references into an offline\npart (run on plan) and a live part (doctor only); AWS, ESXi and\nTailscale were already offline. infra doctor runs the same checks as\nbefore. The host SSH probe and OPNsense endpoint support stay out of\nthe plan pass. Kubernetes is left out: its validator was never wired\ninto doctor either (#1435).\n\nRecords the decision in ADR-0023.\n\nAddresses #1433\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-16T17:25:51Z",
          "tree_id": "ede78daeb335bb2c1dc9bf31eb04390ca42e0f71",
          "url": "https://github.com/endavis/infrafoundry/commit/cff4f4aaf86d28aebb63a480aa6225d6d118c015"
        },
        "date": 1794850010578,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 48.20572019075997,
            "unit": "iter/sec",
            "range": "stddev: 0.0002513125145160559",
            "extra": "mean: 20.744426098039693 msec\nrounds: 51"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7759.021421020285,
            "unit": "iter/sec",
            "range": "stddev: 0.000009505645430869017",
            "extra": "mean: 128.88223214474684 usec\nrounds: 8331"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "a9b0f66d3ae0e0fbae1873ea1eee1d6994b8806f",
          "message": "feat: wire kubernetes validation into infra doctor and infra plan (merges PR #1437, addresses #1435)\n\nKubernetesValidator was never called: KubernetesProvider inherited the\nno-op validate_references and validate_connectivity. The provider now\nimplements validate_connectivity, validate_references,\nvalidate_references_in_context and validate_offline (ADR-0023), so\ninfra doctor runs the local and cluster checks and infra plan/apply run\nthe offline ones.\n\nFixes the checks that would otherwise give false errors or crash once\nthey run: a string service selector, non-dict env_from entries, Helm\nrepository required for oci:// and path charts, the CRD check reading\ntop-level apiVersion instead of manifest.apiVersion, and namespaces\ncreated by a Helm release. A kubeconfig that does not exist yet (cluster\ncreated in the same apply) is now a warning.\n\nKubeconfig resolution follows KUBECONFIG, kubeconfig_path, then\n~/.kube/config, as Terraform does. Cluster checks support\nclient-certificate auth (data and file forms) and use inline\ncertificate-authority-data for TLS verification instead of disabling it;\ninline material goes to 0600 files in a private temp directory that is\nremoved after validation.\n\nAddresses #1435\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-16T17:53:51Z",
          "tree_id": "d641227c5eefc558b875b089f962a142a20b695d",
          "url": "https://github.com/endavis/infrafoundry/commit/a9b0f66d3ae0e0fbae1873ea1eee1d6994b8806f"
        },
        "date": 1794851689511,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 106.8529769948324,
            "unit": "iter/sec",
            "range": "stddev: 0.00014188211007978223",
            "extra": "mean: 9.358653620369994 msec\nrounds: 108"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 15958.09960447916,
            "unit": "iter/sec",
            "range": "stddev: 0.00001696122934272291",
            "extra": "mean: 62.66410316923435 usec\nrounds: 17670"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "64893c6053c87b582f030b987149d490d34d2e92",
          "message": "feat: validate carp vhid uniqueness and vip subnet membership (merges PR #1438, addresses #1391)\n\nAdd VirtualIPTopologyValidator, an offline OPNsense validator that runs\non infra plan, apply and doctor (ADR-0023):\n\n- Warn when one CARP VHID is used on more than one interface, naming\n  every VIP involved. The same VHID on one interface is not reported.\n- Error when a CARP VIP address is outside the static network of its\n  interface assignment, unless it is inside an ipalias network on that\n  interface. Skipped when the interface address is not static in config\n  (DHCP, none, track-interface, no assignment), for IPv6 link-local and\n  on an address-family mismatch. ipalias and proxyarp VIPs are not\n  checked, since both are used outside the interface subnet.\n\nVirtualIPValidator is unchanged.\n\nAddresses #1391\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-17T09:59:12Z",
          "tree_id": "bf7b0b5276cc1a29735a59405d26ed4548ce5dbc",
          "url": "https://github.com/endavis/infrafoundry/commit/64893c6053c87b582f030b987149d490d34d2e92"
        },
        "date": 1794909616705,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 68.38747700488454,
            "unit": "iter/sec",
            "range": "stddev: 0.0010027510109803018",
            "extra": "mean: 14.622560208334276 msec\nrounds: 72"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12822.717987401878,
            "unit": "iter/sec",
            "range": "stddev: 0.000004902712545878663",
            "extra": "mean: 77.98658607188308 usec\nrounds: 13541"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "69fe42df7489223c226924c5a27b34535cf13da1",
          "message": "feat: add opnsense hasync.settings component for ha pairing (merges PR #1439, addresses #1389)\n\nManage System > High Availability > Settings through core/hasync/get,\nset and reconfigure, as the singleton hasync.settings (YAML\nopnsense.hasync.settings, snake_case keys mapped to the 11 wire\nfields). A changed apply writes once and runs one hasync reconfigure\nfrom the hasync_reconfigure finalization hook. Destroy is a no-op.\n\npassword must be a secret:// reference resolved through the shared\nOPNsense secrets helper (a literal is a validation warning); it is\nredacted in plan output, never logged, and exported by config migrate\nonly as a placeholder. If a release stops returning it in clear, it is\ntreated as write-only and is sent with update_password or with another\nchange.\n\nValidation: the offline validator checks keys, types, IPs, the pfsync\nversion and the password form on every plan; infra doctor rejects a\npfsync_interface or sync_items entry the box does not offer, and the\nmanager refuses them at apply before any write.\n\nADR-0013 moves <hasync> into scope; ADR-0014 records the component.\n\nAddresses #1389\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-17T10:53:39Z",
          "tree_id": "3d09ab268e2a494eb28a9f4ba1471258f8084b6e",
          "url": "https://github.com/endavis/infrafoundry/commit/69fe42df7489223c226924c5a27b34535cf13da1"
        },
        "date": 1794912877917,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 107.01061257232234,
            "unit": "iter/sec",
            "range": "stddev: 0.00015230544165065362",
            "extra": "mean: 9.344867541283882 msec\nrounds: 109"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 16570.991052484915,
            "unit": "iter/sec",
            "range": "stddev: 0.0000030263620450133287",
            "extra": "mean: 60.3464208527253 usec\nrounds: 17638"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "f6448a41fc2be49c08c576ea96c26c851b2b3464",
          "message": "feat: trigger opnsense ha config sync after apply (merges PR #1440, addresses #1390)\n\nAfter a successful OPNsense direct-API apply that changed something,\nthe provider's new post_apply_hook reads synchronizetoip from\ncore/hasync/get and, when a backup is set, calls\ncore/hasync_status/version as a preflight and then\ncore/hasync_status/restartAll, the action behind the GUI's\n\"Synchronize and reconfigure all\". It runs once, after the finalization\nhooks, on the success path only. A failure fails the apply with an\nAPIError naming the backup and the endpoint's message.\n\nProvider settings: ha_sync_after_apply (true by default; false turns it\noff; \"always\" also syncs when nothing changed, to re-sync after a failed\nsync) and ha_sync_timeout (300 s; an unreachable backup takes about\n60 s to report). Both are checked by the offline validator.\n\nOPNsense's exec_sync step always reports done, so a failed config push\ninside restartAll is not reported; the docs record this and the source\nand probe evidence. ADR-0014 is amended with the runner's post-apply\nhook.\n\nAddresses #1390\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-17T11:18:43Z",
          "tree_id": "93ff404503a18477b912a009f49de201f86cd783",
          "url": "https://github.com/endavis/infrafoundry/commit/f6448a41fc2be49c08c576ea96c26c851b2b3464"
        },
        "date": 1794914395049,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 74.6132711279995,
            "unit": "iter/sec",
            "range": "stddev: 0.0004593352204457344",
            "extra": "mean: 13.402441481013401 msec\nrounds: 79"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 14316.822876544593,
            "unit": "iter/sec",
            "range": "stddev: 0.000007643108774453147",
            "extra": "mean: 69.84789912001432 usec\nrounds: 15910"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "adf26ab12f68bb63a9274c163ae74533fd7d61ef",
          "message": "feat: report opnsense carp pair health in infra doctor (merges PR #1443, addresses #1393)\n\ninfra doctor now runs a read-only HA health check for the OPNsense\nprovider. It reads per-VIP CARP state from\ndiagnostics/interface/getVipStatus and synchronizetoip from\ncore/hasync/get and, when a sync target is set, asks the peer for its\nversion through core/hasync_status/version, bounded by ha_sync_timeout.\nIt never calls the carpStatus write endpoint and needs no credentials\nbeyond the primary's.\n\nA node with a sync target is the sync source, so its VIPs are expected\nMASTER. Errors: a sync-source VIP not MASTER, INIT/DISABLED VIPs, mixed\nMASTER/BACKUP on a node of unknown role, CARP disallowed, an unreachable\npeer. Warnings: maintenance mode, demotion, CARP VIPs without a sync\ntarget (role unknown), a peer that answers without a version. A single\nnode with no CARP VIPs and no sync target is silent. A both-MASTER split\ncannot be seen from the primary alone; an unreachable peer while all\nVIPs are MASTER says it cannot be ruled out.\n\nAddresses #1393\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-17T11:45:28Z",
          "tree_id": "5c6d4556e146d3a06c68614ebd92061a195ea169",
          "url": "https://github.com/endavis/infrafoundry/commit/adf26ab12f68bb63a9274c163ae74533fd7d61ef"
        },
        "date": 1794915987157,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 104.81807190124667,
            "unit": "iter/sec",
            "range": "stddev: 0.00014766867612361106",
            "extra": "mean: 9.540339579439511 msec\nrounds: 107"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 16385.99991700759,
            "unit": "iter/sec",
            "range": "stddev: 0.000006158125487477085",
            "extra": "mean: 61.027706887882125 usec\nrounds: 17843"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "934768c05d6aedbfb4428cf0fa5b1ebfddb64754",
          "message": "fix: resolve opnsense virtual ip interfaces against managed assignments (merges PR #1444, addresses #1441)\n\nVirtualIPValidator read context.managed_interface_names, which the\nvalidator never populated, so a VIP on a config-only interface\nassignment was reported as an unknown interface. Read\ninterface_assignment_names instead and drop the unused context field.\nAdd a regression test that goes through OPNsenseValidator.\n\nAddresses #1441\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-17T11:55:53Z",
          "tree_id": "b9e19781b99df72cc274761467bc69d18ccbdc51",
          "url": "https://github.com/endavis/infrafoundry/commit/934768c05d6aedbfb4428cf0fa5b1ebfddb64754"
        },
        "date": 1794916621548,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 48.65987090370757,
            "unit": "iter/sec",
            "range": "stddev: 0.0005160357095007269",
            "extra": "mean: 20.550814900000205 msec\nrounds: 50"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7837.823169586497,
            "unit": "iter/sec",
            "range": "stddev: 0.000011259825163611866",
            "extra": "mean: 127.58644567031709 usec\nrounds: 8338"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "c445297e3e1db534b726e9fef2354cb1e9683a00",
          "message": "feat: trigger opnsense ha config sync after destroy (merges PR #1445, addresses #1442)\n\nOPNsenseDirectRunner.destroy now calls the provider's post_apply_hook once\nafter all deletes, so the HA backup loses destroyed objects. It honors the\nsame ha_sync_after_apply and ha_sync_timeout settings and skips without a\nsync target. A sync failure fails the destroy with the endpoint's message.\n\nAddresses #1442\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-17T12:07:14Z",
          "tree_id": "056dc81c7f6f50cfdf34b9ff256b68643822b51f",
          "url": "https://github.com/endavis/infrafoundry/commit/c445297e3e1db534b726e9fef2354cb1e9683a00"
        },
        "date": 1794917310234,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 72.52659552218896,
            "unit": "iter/sec",
            "range": "stddev: 0.0004015574698015804",
            "extra": "mean: 13.788045513511765 msec\nrounds: 74"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12828.084261443984,
            "unit": "iter/sec",
            "range": "stddev: 0.000009844735565400738",
            "extra": "mean: 77.95396254182663 usec\nrounds: 13722"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "0e4023b96f9b506f94205fb0d138a049f9628004",
          "message": "fix: make opnsense ha sync skip line fit destroy (merges PR #1448, addresses #1446)\n\nThe skip line said \"apply changed nothing\" even when the run was a\ndestroy, since both paths share run_ha_sync_after_apply. Reword it to\n\"HA sync skipped: nothing changed\" and update the provider docs list.\n\nAddresses #1446\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-17T12:18:12Z",
          "tree_id": "c407952d59b5d700a3ad6b72c209fb374b558c71",
          "url": "https://github.com/endavis/infrafoundry/commit/0e4023b96f9b506f94205fb0d138a049f9628004"
        },
        "date": 1794917959884,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 49.912134873520365,
            "unit": "iter/sec",
            "range": "stddev: 0.00018783566276924025",
            "extra": "mean: 20.035207921561476 msec\nrounds: 51"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7951.765390752343,
            "unit": "iter/sec",
            "range": "stddev: 0.00001027299996108404",
            "extra": "mean: 125.75823743026537 usec\nrounds: 8453"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "7c15c84b9a4fd504ba4a11d33ff427ebf30d79ab",
          "message": "fix: report non-terraform runner failures as deployment errors (merges PR #1449, addresses #1447)\n\nraise_on_runner_failure wrapped every failed runner result in\nTerraformError, so a failed opnsense_direct destroy showed\n\"Terraform Execution Failed\" with a terraform init suggestion. It now\ntakes the runner name and raises DeploymentError (IF-RUNNER-003) with a\nrunner-neutral message for runners other than terraform and opentofu.\nTerraform runner failures keep TerraformError.\n\nAddresses #1447\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-17T12:23:59Z",
          "tree_id": "524758ba52acd44b8a891d7ca436b347bb64d149",
          "url": "https://github.com/endavis/infrafoundry/commit/7c15c84b9a4fd504ba4a11d33ff427ebf30d79ab"
        },
        "date": 1794918310156,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 70.39724721073325,
            "unit": "iter/sec",
            "range": "stddev: 0.0010234632171186029",
            "extra": "mean: 14.205100904109402 msec\nrounds: 73"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12913.786004505133,
            "unit": "iter/sec",
            "range": "stddev: 0.000004387407841856631",
            "extra": "mean: 77.4366246777775 usec\nrounds: 13591"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "ea0efa9ea026e44a27faad6b5e5df6e79bcd9316",
          "message": "feat: add an optional sync nic to the opnsense-vm blueprint (merges PR #1454, addresses #1451)\n\nAdd sync_bridge, sync_vlan, sync_ip and sync_prefix inputs. When\nsync_bridge is set, vm.yaml adds a third e1000 NIC (em2) and the\nbootstrap PHP assigns it as opt1 (SYNC) with a static address and pass\nrules for pfsync and HTTPS config sync from the sync subnet. Without\nsync_bridge the VM and bootstrap are unchanged.\n\nAddresses #1451\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-17T12:51:46Z",
          "tree_id": "fa2cacd14b7f0a56dc840f6e27984fc1a59f1551",
          "url": "https://github.com/endavis/infrafoundry/commit/ea0efa9ea026e44a27faad6b5e5df6e79bcd9316"
        },
        "date": 1794919990663,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 59.695544875442565,
            "unit": "iter/sec",
            "range": "stddev: 0.001045179107299796",
            "extra": "mean: 16.75166885714076 msec\nrounds: 63"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10696.98642658899,
            "unit": "iter/sec",
            "range": "stddev: 0.000007316989624668761",
            "extra": "mean: 93.4842730579098 usec\nrounds: 12100"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "6f6d5b3b4df98f45cec73ce483d4c3c2b9f77c09",
          "message": "docs: use rfc 5737 addresses for every private-range example value (merges PR #1455, addresses #1453)\n\n* docs: use rfc 5737 addresses for example values in blueprints and docs\n\nReplace example addresses from the 172.16.0.0/12 example range with RFC 5737\ndocumentation addresses in 13 blueprint, docs and example-config files, keeping\nsubnets, gateways, DHCP ranges and VIPs consistent within each file.\n\nThe opnsense-vm blueprint's pve_host input no longer has a default: it is a\nper-site value, so a missing value now fails loudly instead of pointing at an\naddress that looks real. The README moves it to the required inputs table.\n\nTest assertions changed to follow the example-config values (no other test\nchanges):\n- tests/unit/test_service_vm_blueprint.py: the two ip_address assertions that\n  load the service-vm example package\n- tests/unit/test_proxmox_k3s_cluster_blueprint.py: the four assertions on the\n  k3s-cluster example package's server_ip and node ip_address values\n\nAddresses #1453\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* docs: use rfc 5737 addresses for every private-range example value\n\nExtends the first commit to all three RFC 1918 ranges across\nblueprints, docs, example-config, source docstrings and test data.\nTest data and the assertions on those values change together; no\ntest was removed, skipped or changed in what it checks. Networks\nlarger than a /24 map to a documentation /24 with their subnets\nsplit inside it.\n\nKept: Unbound private-address list definitions and their tests, the\nk3s default cluster and service CIDRs, and the RFC 1918 block\nadvertised as a Tailscale route.\n\nAddresses #1453\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-17T13:24:44Z",
          "tree_id": "acaccb576abe41910281abf549fa11395992a8a3",
          "url": "https://github.com/endavis/infrafoundry/commit/6f6d5b3b4df98f45cec73ce483d4c3c2b9f77c09"
        },
        "date": 1794921954279,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 61.291112520462825,
            "unit": "iter/sec",
            "range": "stddev: 0.0005879920548564226",
            "extra": "mean: 16.315579190476225 msec\nrounds: 63"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 11015.84523509577,
            "unit": "iter/sec",
            "range": "stddev: 0.00000955849836185924",
            "extra": "mean: 90.77832691531148 usec\nrounds: 12465"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "1ee8c091079e1e9d9638df6e0b7609166ccd1816",
          "message": "feat: support more than one opnsense firewall per environment (merges PR #1456, addresses #1450)\n\nEach extra firewall is a provider instance with id opnsense@<name>; the\nprimary keeps the plain opnsense id, so flat api_url/api_key/api_secret\nconfigs and existing state rows are unchanged and no state migration is\nneeded. Settings take a firewalls map plus primary; resources select a\nfirewall per entry, per file, or per package manifest. Plan, apply,\ndestroy and doctor run once per firewall with labelled output, infra\ncommands gain --firewall, and ha_backup enables a CARP pair check in\ninfra doctor. Adds ADR-0024 and amends ADR-0013/0014/0016/0018/0023.\n\nAddresses #1450\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-17T13:29:51Z",
          "tree_id": "22cb54ebc15c5262dfe5e378a624d6de3fe3a9ab",
          "url": "https://github.com/endavis/infrafoundry/commit/1ee8c091079e1e9d9638df6e0b7609166ccd1816"
        },
        "date": 1794922249480,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 47.51319791067437,
            "unit": "iter/sec",
            "range": "stddev: 0.00026475787829233",
            "extra": "mean: 21.04678371428539 msec\nrounds: 49"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7794.049199550787,
            "unit": "iter/sec",
            "range": "stddev: 0.000013044414906656877",
            "extra": "mean: 128.30301354238762 usec\nrounds: 8418"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "3cad8c41828ea2643287736097e3bda7e055a3be",
          "message": "feat: update opnsense firmware through system.firmware (merges PR #1457, addresses #1452)\n\nAdd an opt-in minor firmware update to the system.firmware component.\nWith update: true, plan runs a firmware check and shows a pending update\nas a change. Apply starts the update, waits for the job and any reboot\n(update_timeout, default 1800 s), verifies the version, and does this\nbefore plugin installs so a fresh box can install plugins in one run.\nWithout update, behavior is unchanged. Major upgrades are not supported.\n\nAddresses #1452\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-17T13:35:16Z",
          "tree_id": "6c703949f79a44fae3bc70d4fda15e8bb57300fe",
          "url": "https://github.com/endavis/infrafoundry/commit/3cad8c41828ea2643287736097e3bda7e055a3be"
        },
        "date": 1794922577314,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 73.03316510839332,
            "unit": "iter/sec",
            "range": "stddev: 0.0006099336458690218",
            "extra": "mean: 13.692409448718733 msec\nrounds: 78"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13909.381516874968,
            "unit": "iter/sec",
            "range": "stddev: 0.000005039335600915736",
            "extra": "mean: 71.89392273026607 usec\nrounds: 15530"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "96f56cca8f281e852d5f95b7e4a32de1d7e733ff",
          "message": "fix: resolve templates by provider type for non-primary opnsense firewalls (merges PR #1463, addresses #1462)\n\nA non-primary firewall's provider is named opnsense@<name> (#1450).\nTemplate lookups used that name, so its Terraform generation failed with\n\"Template not found: opnsense@<name>/provider.tf.j2\". The templates\ndirectory and the default provider, variables and outputs templates now\nresolve by provider type.\n\nget_terraform_env_vars read the flat opnsense settings, which a\nfirewalls: map does not have, so no TF_VAR_opnsense_* was set for any\nfirewall. It now reads each firewall's own settings, and OPNSENSE_* env\noverrides reach only the primary. reset_kea_dhcpv4/6 use the provider's\nown name instead of \"opnsense\".\n\nGenerated directories and local Terraform state stay per instance on\npurpose; the primary keeps generated/<env>/terraform/opnsense/.\n\nAddresses #1462\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-17T14:20:25Z",
          "tree_id": "bf9c30b0513da39a2f4923cc9e63f018c0038ca9",
          "url": "https://github.com/endavis/infrafoundry/commit/96f56cca8f281e852d5f95b7e4a32de1d7e733ff"
        },
        "date": 1794925282105,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 59.818107780031255,
            "unit": "iter/sec",
            "range": "stddev: 0.00050176834780563",
            "extra": "mean: 16.71734591935428 msec\nrounds: 62"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 11266.642305500965,
            "unit": "iter/sec",
            "range": "stddev: 0.000007607486424509565",
            "extra": "mean: 88.7575883643477 usec\nrounds: 12307"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "c3b26fad0505d302d9cd0c5a5078147cc7835557",
          "message": "fix: target the sync interface address in the opnsense-vm sync https rule (merges PR #1468, addresses #1466)\n\nfix: use the symbolic opt1ip destination for the opnsense-vm sync https rule\n\nThe bootstrap's HTTPS rule on the sync interface wrote the node's sync\naddress as a literal destination. With rules in sync_items, the primary's\nrule replaced the backup's, so the backup stopped accepting config sync on\nits own address. Use the symbolic opt1ip network, as the LAN rule does with\nlanip, so the rule means \"this node's sync address\" on both nodes.\n\nExisting VMs need a rebuild or a managed replacement rule; the README says so.\n\nAddresses #1466\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-17T15:38:23Z",
          "tree_id": "90ed14b5cf2a4967990e359893a30b82b8b1209c",
          "url": "https://github.com/endavis/infrafoundry/commit/c3b26fad0505d302d9cd0c5a5078147cc7835557"
        },
        "date": 1794929973153,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 68.08129176697047,
            "unit": "iter/sec",
            "range": "stddev: 0.0008688155346630287",
            "extra": "mean: 14.688322945205169 msec\nrounds: 73"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12783.45962347607,
            "unit": "iter/sec",
            "range": "stddev: 0.000005216725283264503",
            "extra": "mean: 78.2260850703951 usec\nrounds: 13624"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "9d3c58a0d55bc90638fa3391414d9470d393e795",
          "message": "fix: send combined network and check results for opnsense virtual ip writes (merges PR #1469, addresses #1465)\n\nOPNsense's VipSettingsController reads vip.network as \"<address>/<bits>\"\nand splits it into the subnet and subnet_bits model fields. The service\nsent the bare prefix length, so adds were rejected, and because add,\nupdate and delete never checked the result the apply reported success\nand the plan never converged.\n\n- send network as \"<address>/<bits>\" in to_payload (YAML shape unchanged)\n- read live rows via subnet/subnet_bits (searchItem address is combined)\n  and getItem network, so the diff key uses the bare address\n- compare network in combined form in _needs_update\n- raise APIError with the validations when add, update or delete fail\n\nExisting tests changed (wire/row format only, same behavior tested):\n- test_virtual_ip_service.py _live helper raw row: address \"A\" -> \"A/24\";\n  network \"24\" -> subnet \"A\" + subnet_bits \"24\"\n- TestPayloadProxyArp.test_proxyarp_minimal_fields: network == \"24\" ->\n  \"192.0.2.10/24\"\n- TestExportToYaml.test_ipalias_exports: searchItem row address\n  \"192.0.2.10\" -> \"192.0.2.10/24\", network \"24\" -> subnet + subnet_bits;\n  getItem network \"24\" -> \"192.0.2.10/24\"\n- TestExportToYaml.test_carp_export_redacts_password: same reshaping with\n  192.0.2.1 (row) and getItem network \"24\" -> \"192.0.2.1/24\"\n- TestLiveToExportConfig.test_ipalias_decoding, ...proxyarp_no_extra_fields:\n  getItem network \"24\" -> \"192.0.2.10/24\"\n- TestLiveToExportConfig.test_carp_decoding_password_placeholder: getItem\n  network \"24\" -> \"192.0.2.1/24\"\n- test_virtual_ip_manager.py _live helper raw row: address \"A\" -> \"A/24\";\n  network \"24\" -> subnet \"A\" + subnet_bits \"24\"\n\nAddresses #1465\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-17T15:43:14Z",
          "tree_id": "940c2262f1501094c142749060a9cd5d59545700",
          "url": "https://github.com/endavis/infrafoundry/commit/9d3c58a0d55bc90638fa3391414d9470d393e795"
        },
        "date": 1794930256521,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 48.82811365126272,
            "unit": "iter/sec",
            "range": "stddev: 0.0002150512689564955",
            "extra": "mean: 20.480004760006523 msec\nrounds: 50"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7863.175302665192,
            "unit": "iter/sec",
            "range": "stddev: 0.000009636027706480924",
            "extra": "mean: 127.17508659142496 usec\nrounds: 8338"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "5fcfd4b0c2979108834b1be9ef9de8611582b443",
          "message": "fix: run terraform non-interactively so missing variables fail fast (merges PR #1471, addresses #1467)\n\nfix: pass -input=false and close stdin for terraform runner commands\n\nTerraform prompts on stdin for a required variable with no value, so a\nplan or apply with a missing TF_VAR hung and held the state lock. Add\n-input=false to init, plan, apply and destroy, and give every runner\nsubprocess stdin=DEVNULL as defence in depth. Commands that reject the\nflag (state, validate, show, version) get only the stdin change.\n\nAddresses #1467\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-17T17:31:33Z",
          "tree_id": "f6253618e094debb70e0644df6451648ba4f6085",
          "url": "https://github.com/endavis/infrafoundry/commit/5fcfd4b0c2979108834b1be9ef9de8611582b443"
        },
        "date": 1794936761140,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 73.72536588220413,
            "unit": "iter/sec",
            "range": "stddev: 0.0006616068435950887",
            "extra": "mean: 13.563852658225745 msec\nrounds: 79"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 14520.211121140983,
            "unit": "iter/sec",
            "range": "stddev: 0.000003999845438132879",
            "extra": "mean: 68.86952205151003 usec\nrounds: 16144"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "43ac354740fd27671e963f60a2dd3cab5a7b6a24",
          "message": "feat: apply a fresh opnsense box in one run with a firmware update (merges PR #1472, addresses #1458)\n\n* feat: defer version-gated opnsense types behind a firmware update\n\nWith system.firmware update: true in the run, a type the box's current\nversion cannot serve (an endpoint-support error or an\nUnsupportedVersionError from its manager) no longer fails the whole\nplan. The plan lists it as deferred, apply runs every other type first,\nthen re-checks the deferred types against the updated box and applies\nthem; one still unsupported fails with the normal error. Without\nupdate: true behaviour is unchanged. Gateway ordering is not changed:\na firmware update ran fine before the gateway existed.\n\nAddresses #1458\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* feat: set the gateway before a firmware update in one apply\n\nWith system.firmware update: true in the run, the forward pass applies\ninterfaces.vlans, interfaces.assignments and routing.gateways first, then\nsystem.firmware, then every other type in table order, then the deferred\ntypes. The update needs internet access, which the gateway provides.\nWithout update: true the order is unchanged, and the delete pass keeps\nreverse table order.\n\nAddresses #1458\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-17T17:41:18Z",
          "tree_id": "785fd21419cd6bf3d6afe15fc3df888774066329",
          "url": "https://github.com/endavis/infrafoundry/commit/43ac354740fd27671e963f60a2dd3cab5a7b6a24"
        },
        "date": 1794937342121,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 70.77962318989941,
            "unit": "iter/sec",
            "range": "stddev: 0.000383228533402573",
            "extra": "mean: 14.128360041095906 msec\nrounds: 73"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12717.618103965853,
            "unit": "iter/sec",
            "range": "stddev: 0.000005093286251529089",
            "extra": "mean: 78.631076340322 usec\nrounds: 13597"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "c5b4a6a239f18a1d00bb854e5c9edf33fb823c58",
          "message": "fix: check a declared ha_backup node as a carp backup in doctor (merges PR #1473, addresses #1470)\n\nA firewall that another entry names as its ha_backup now has every CARP\nVIP expected BACKUP (MASTER is an error) and no longer gets the\nrole-unknown warning. Single firewalls and primaries are unchanged.\n\nAddresses #1470\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-17T17:46:42Z",
          "tree_id": "b2a369b858159302caa7331ae0cb1ede2fb77c4d",
          "url": "https://github.com/endavis/infrafoundry/commit/c5b4a6a239f18a1d00bb854e5c9edf33fb823c58"
        },
        "date": 1794937670400,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 44.22600253629417,
            "unit": "iter/sec",
            "range": "stddev: 0.0004136369909907259",
            "extra": "mean: 22.61113242553061 msec\nrounds: 47"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7750.423318537343,
            "unit": "iter/sec",
            "range": "stddev: 0.00000988976573526522",
            "extra": "mean: 129.02521048214427 usec\nrounds: 8338"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "063c86be758c41c54e8a6b6cf010c8f69ad61291",
          "message": "fix: scope the blueprint requirements check to the targeted resources (merges PR #1475, addresses #1461)\n\nfix: scope the blueprint requirements check to targeted resources\n\nThe requirements preflight narrowed by package and provider only, so\n`-r/--resource` still checked every blueprint in the environment and an\nunrelated blueprint's missing package blocked the run. Pass the resource\nfilter through ensure/check/sync and keep only blueprints whose packages\ndeclare a targeted resource. `deps check` and `deps sync` gain -r/--resource.\n\nAddresses #1461\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-17T18:25:58Z",
          "tree_id": "4a7cc243e5812022f63bffd5b255389f5943a395",
          "url": "https://github.com/endavis/infrafoundry/commit/063c86be758c41c54e8a6b6cf010c8f69ad61291"
        },
        "date": 1794940021769,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 92.63312929008782,
            "unit": "iter/sec",
            "range": "stddev: 0.0008967869676032461",
            "extra": "mean: 10.795273868687113 msec\nrounds: 99"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 15642.244954402031,
            "unit": "iter/sec",
            "range": "stddev: 0.000003335638552713203",
            "extra": "mean: 63.929442539421466 usec\nrounds: 16681"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "864973e9e12f8bedce549115a09e02593d935127",
          "message": "fix: give each provider its own remote terraform state location (merges PR #1476, addresses #1464)\n\nProviders in one environment all rendered the same backend key, prefix\nor workspace name, so they overwrote or locked each other's state.\n\nWith one backend-rendering provider the configured location is\nunchanged. With several, the provider id is inserted per backend type\n(s3/azurerm key path, gcs prefix, remote workspace, postgres schema).\nbackend.bare_key_provider pins one provider to the bare location, and a\n{provider} placeholder overrides the automatic rule. A warning names the\nprovider, old and new location and the terraform init -migrate-state\nsteps whenever the automatic rule moves a location. State is never moved\nsilently. The local backend is unaffected.\n\nAdds ADR-0025 and documents the rule, the pin, the placeholder and the\nmigration steps.\n\nAddresses #1464\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-17T18:55:16Z",
          "tree_id": "abd190aae0cdb805a5109068f9476f3e9768431e",
          "url": "https://github.com/endavis/infrafoundry/commit/864973e9e12f8bedce549115a09e02593d935127"
        },
        "date": 1794941767308,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 105.7184186024581,
            "unit": "iter/sec",
            "range": "stddev: 0.0003126074210270902",
            "extra": "mean: 9.459089657407613 msec\nrounds: 108"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 16768.14398001911,
            "unit": "iter/sec",
            "range": "stddev: 0.0000033604862941220772",
            "extra": "mean: 59.6368925023305 usec\nrounds: 17405"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "b18a2cc2dbfaf8c51af537d9f588e99add9440f9",
          "message": "fix: refuse a plan that reuses an orphaned resource's vm id (merges PR #1477, addresses #1459)\n\nRenaming a blueprint VM package left the old resource in Terraform state:\na scoped plan showed only an add, and the apply collided on the vmid while\nthe old VM kept running.\n\nPlan now compares the provider's state with the addresses the current\npackages generate. State entries no package declares are reported as\norphans, with a warning on both filtered and unfiltered runs. When a new\nresource would take the VM id of an orphan, plan (and so apply) stops with\nIF-VALIDATION-008, naming both addresses and the destroy command. The check\nonly reads state (state list, and show -json when needed); drift detection\ndoes not run it.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-18T09:42:06Z",
          "tree_id": "d38348d9bc21bacfe32fd2fb5c333273e6fe9b5b",
          "url": "https://github.com/endavis/infrafoundry/commit/b18a2cc2dbfaf8c51af537d9f588e99add9440f9"
        },
        "date": 1794994997448,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 69.13315302201295,
            "unit": "iter/sec",
            "range": "stddev: 0.0008019845551157208",
            "extra": "mean: 14.464840041095568 msec\nrounds: 73"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12627.285440841122,
            "unit": "iter/sec",
            "range": "stddev: 0.00000923751183329936",
            "extra": "mean: 79.19358477204017 usec\nrounds: 13554"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "c2c1e1e965348b1053ab1d972f940d8c413161a9",
          "message": "feat: let hasync.settings reset a node to ha sync off (merges PR #1478, addresses #1460)\n\nAdd a `reset: true` key to hasync.settings. It writes the defaults for the\nsync target, credentials, pfsync peer and interface, pfsync version and sync\nitems, and clears the stored password. A node already at defaults plans clean.\nThe password is only ever shown as [REDACTED]. Removing the block does not\nreset; `reset: true` is the explicit form.\n\nAddresses #1460\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-18T10:09:22Z",
          "tree_id": "39174045b9c7122ce44f5d03d06b41e6b8dd4939",
          "url": "https://github.com/endavis/infrafoundry/commit/c2c1e1e965348b1053ab1d972f940d8c413161a9"
        },
        "date": 1794996625962,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 49.330800510767574,
            "unit": "iter/sec",
            "range": "stddev: 0.0007657782948440093",
            "extra": "mean: 20.271311019607865 msec\nrounds: 51"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7957.625781460773,
            "unit": "iter/sec",
            "range": "stddev: 0.000010382784306327701",
            "extra": "mean: 125.66562282053317 usec\nrounds: 8431"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "412384760f52b6bd8d31347f5275bbae1c5ae0d2",
          "message": "feat: sync a rebuilt opnsense ha backup when the primary is unchanged (merges PR #1479, addresses #1474)\n\nWith ha_sync_after_apply: true and a no-op apply, compare the primary's\nCARP VIPs (vhid and subnet) with the declared ha_backup firewall. Sync\nwhen the backup is missing one, and skip with a message naming the case\notherwise. An unreadable backup skips with a warning. false and \"always\"\nare unchanged.\n\nAddresses #1474\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-18T10:18:13Z",
          "tree_id": "384fe177e4475bc9907999468fe9b42057b96627",
          "url": "https://github.com/endavis/infrafoundry/commit/412384760f52b6bd8d31347f5275bbae1c5ae0d2"
        },
        "date": 1794997156390,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 67.79519866936505,
            "unit": "iter/sec",
            "range": "stddev: 0.0008164170795493688",
            "extra": "mean: 14.75030709588989 msec\nrounds: 73"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12945.511497088604,
            "unit": "iter/sec",
            "range": "stddev: 0.00000529637788661689",
            "extra": "mean: 77.24685117501122 usec\nrounds: 13788"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "b84038cba928486402120706e650447d37ee3fec",
          "message": "feat: add a read-only mikrotik routeros provider (merges PR #1484, addresses #1480)\n\n* feat: add a read-only mikrotik routeros provider\n\nAdd a `mikrotik` provider for RouterOS 7, managed natively over the REST\nAPI by a new direct runner (`mikrotik_rest`). ADR-0026 records why it is\nnative rather than generated Terraform: enabling bridge vlan-filtering\nsafely needs phased ordering that one parallel Terraform graph cannot\nexpress, and existing objects are adopted without imports.\n\nThis first part covers settings and secrets, the REST client, offline\nand doctor validation, and a read-only `infra plan` for seven resource\ntypes. The plan shows the diff, the apply phase order and the lock-out\nrefusals, including for a management address held by a DHCP lease. It\nalso wires `infra drift detect` to direct runners that support drift.\n`infra apply` and `infra destroy` fail with a pointer to #1483, which\nadds the write side.\n\nAddresses #1480\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* test: assert the exact unresolvable-host refusal message\n\nAddresses #1480\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-18T12:39:44Z",
          "tree_id": "08df3ae5b511a59b1fd78833ff1a07fb7421a74a",
          "url": "https://github.com/endavis/infrafoundry/commit/b84038cba928486402120706e650447d37ee3fec"
        },
        "date": 1795005641279,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 57.97785655203291,
            "unit": "iter/sec",
            "range": "stddev: 0.0009150202438149155",
            "extra": "mean: 17.247964300000262 msec\nrounds: 60"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10682.830635943368,
            "unit": "iter/sec",
            "range": "stddev: 0.000006710229265369921",
            "extra": "mean: 93.60814882110064 usec\nrounds: 11282"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "12dcd5fca6b7b6d271d17586f344b7615f5d066b",
          "message": "feat: add apply and destroy to the mikrotik routeros provider (merges PR #1486, addresses #1483)\n\nApply runs the plan's phased steps (filtering off, creates and member\nunions, filtering on, narrowing and updates, deletes, services) over the\nRouterOS REST write verbs and stops at the first error, naming the failed\nstep and the steps already done. Refusals are re-checked before any write.\nabsent: true and managed-set deletes follow ADR-0018, and released rows\nare reported. Destroy deletes only declared, deletable objects and is\nrefused whole when it would remove the management path. The runner gains\nmanaged-set dispatch and resource ids.\n\nUnit-tested against a fake RouterOS client for #1483; live verification\nagainst a CHR VM follows separately.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-18T13:02:25Z",
          "tree_id": "c96326a8b847a59af8a92c58f7ca40650d9f8754",
          "url": "https://github.com/endavis/infrafoundry/commit/12dcd5fca6b7b6d271d17586f344b7615f5d066b"
        },
        "date": 1795007017366,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 67.94914294829431,
            "unit": "iter/sec",
            "range": "stddev: 0.00154500229035672",
            "extra": "mean: 14.716889082191175 msec\nrounds: 73"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13038.882497734772,
            "unit": "iter/sec",
            "range": "stddev: 0.000005233149452120284",
            "extra": "mean: 76.69368906221287 usec\nrounds: 13842"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "41c6f9402123ef049b042c4ac52c1a6fbaf2177c",
          "message": "feat: add a routeros chr test blueprint with .img.zip disk import (merges PR #1487, addresses #1485)\n\nProxmox disk-image import accepts .img.zip: the validator allows it, and\nthe image phase extracts the single .img member with python3 zipfile on\nthe host (no unzip there), with sha256 checked against the archive. The\n.bz2 render is unchanged.\n\nThe routeros-chr blueprint imports MikroTik's CHR image, attaches a\nmanagement NIC and trunk NICs, and bootstraps over the serial console:\nadmin password, identity, optional static address, www service. The\nexpect script answers each password prompt once, because RouterOS\nredraws the new-password line; it runs with log_user 0 and scrubs the\npassword from its log file, and the role shows only status lines.\n\nVerified live for #1485 against RouterOS 7.25.1 CHR: apply, REST with the\nbootstrapped credentials, destroy.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-18T14:53:43Z",
          "tree_id": "388bc6e65158802a9714a6f95b80f6c0361733b0",
          "url": "https://github.com/endavis/infrafoundry/commit/41c6f9402123ef049b042c4ac52c1a6fbaf2177c"
        },
        "date": 1795013684402,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 63.11773917422827,
            "unit": "iter/sec",
            "range": "stddev: 0.0010654511643833939",
            "extra": "mean: 15.84340651428643 msec\nrounds: 70"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12492.360049999876,
            "unit": "iter/sec",
            "range": "stddev: 0.000010644556007788994",
            "extra": "mean: 80.04892558312149 usec\nrounds: 13720"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "2c4bdc0aa126869cf41a1058a6a436f8f21a53de",
          "message": "docs: record live verification of the mikrotik provider (merges PR #1490, addresses #1489)\n\nThe provider page and ADR-0026 said live verification on a RouterOS CHR\nwas pending. It ran (#1483, on the routeros-chr blueprint from #1485), so\nthe note now lists what was verified and keeps console access only as a\nprecaution for new hardware. Addresses #1489.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-18T15:10:53Z",
          "tree_id": "1eab55bcf49815a51d30eaa612313b2568eb6a05",
          "url": "https://github.com/endavis/infrafoundry/commit/2c4bdc0aa126869cf41a1058a6a436f8f21a53de"
        },
        "date": 1795014724719,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 49.349360122338105,
            "unit": "iter/sec",
            "range": "stddev: 0.00013106604144472108",
            "extra": "mean: 20.26368725999646 msec\nrounds: 50"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7768.695369197507,
            "unit": "iter/sec",
            "range": "stddev: 0.000009727292919533966",
            "extra": "mean: 128.7217418725093 usec\nrounds: 8275"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "71457a314113800ae4fa5ab618cbb04eb1a982f9",
          "message": "fix: plan drift in the environment's terraform dir and isolate provider failures (merges PR #1491, addresses #1488)\n\nDriftDetector called set_environment only on the direct-runner path, so\nevery Terraform provider was planned in the env-less generated/terraform/\n<provider> directory and failed. One try block also wrapped the whole\nprovider loop, so the first failure stopped drift detection for every\nprovider after it.\n\nThe Terraform path now sets the environment before planning, and each\nprovider is checked in its own handler: a failure is recorded as that\nprovider's result (parsed False, has_changes False) with a warning, and\nthe loop continues. KeyboardInterrupt and SystemExit still propagate.\n\nTwo existing tests in test_drift_detector.py get set_environment on their\nSimpleNamespace provider stubs (approved); their assertions are unchanged.\n\nAddresses #1488.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-18T15:29:07Z",
          "tree_id": "6fc4754e81e3952c7dadd2678349f0e3d4821bb0",
          "url": "https://github.com/endavis/infrafoundry/commit/71457a314113800ae4fa5ab618cbb04eb1a982f9"
        },
        "date": 1795015818682,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 48.74339512738474,
            "unit": "iter/sec",
            "range": "stddev: 0.0004206657862148111",
            "extra": "mean: 20.515600060000452 msec\nrounds: 50"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7926.5271377394265,
            "unit": "iter/sec",
            "range": "stddev: 0.000008443040605072993",
            "extra": "mean: 126.15865468230655 usec\nrounds: 8372"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "f1f9a52930972418fdff489f85b330ff1fe6ecb5",
          "message": "feat: back up unmanaged network device configs with read-only collectors (merges PR #1492, addresses #1481)\n\nAdd `foundry infra collect --env <env> [-d <device>]`. It reads the\nconfiguration of devices InfraFoundry does not manage and writes it to the\nconfig repo. It never writes to a device.\n\n- Collectors:\n  - huawei-ont-web: one login attempt per run, never retried, always logs out.\n  - routeros-rest: /export terse, reusing the MikroTik client.\n  - openwrt-ssh: uci export with keys redacted, ip addr/route, system facts;\n    key auth with strict host-key checking.\n- Config: a `collectors:` section in envs/<env>/settings.yaml, with\n  secret://env_secrets/... credential references resolved per device.\n- Output: device-configs/<env>/<device>/. Secret-bearing exports are\n  SOPS-encrypted whole-file (binary); plaintext exists only in a temp dir\n  that is always removed. A missing .sops.yaml creation rule gives a clear\n  error.\n- Change detection: compares plaintext hashes, decrypting the previous\n  file in memory, so unchanged files are not rewritten. Volatile content is\n  masked for the comparison: the RouterOS export timestamp, ip addr\n  lifetimes, and the ONT's re-salted $2...$ secrets and host-table runtime\n  attributes.\n- One device's failure does not stop the others.\n- ADR-0027, a guide, the CLI reference and AGENTS.md describe the feature.\n\nAddresses #1481.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-18T15:59:21Z",
          "tree_id": "a94707f4c7235e3104c32af815b9036376e1a479",
          "url": "https://github.com/endavis/infrafoundry/commit/f1f9a52930972418fdff489f85b330ff1fe6ecb5"
        },
        "date": 1795017619035,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 98.01780297355688,
            "unit": "iter/sec",
            "range": "stddev: 0.00044686782441929053",
            "extra": "mean: 10.20222826530583 msec\nrounds: 98"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 16415.362321389497,
            "unit": "iter/sec",
            "range": "stddev: 0.000005681747341418997",
            "extra": "mean: 60.91854571476519 usec\nrounds: 18167"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "4f52dc4d76e88201778624a01acedafe229b9bc2",
          "message": "feat: add an openwrt test vm blueprint with .img.gz disk import (merges PR #1494, addresses #1493)\n\n* feat: add an openwrt test vm blueprint with .img.gz disk import\n\nBuild a stock OpenWrt test VM through InfraFoundry (#1493):\n\n- disk_image_source accepts .img.gz; the template derives the raw image\n  name from the suffix and decompresses with gunzip\n- new openwrt-vm blueprint: imports the stock x86-64 image, bootstraps\n  over the serial console with expect (LAN address, SSH key, key-only\n  dropbear, LAN DHCP/RA/DHCPv6/NDP off) and waits for the SSH banner\n- the bootstrap reconnects while the serial socket refuses connections,\n  waits for procd init complete before changing anything, and sends the\n  SSH key in 64-character chunks with a length check, because the\n  console drops characters from long lines\n- log_file -a, so the expect transcript is actually recorded\n- example consumer, README and Proxmox docs\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* fix: press enter again when the openwrt console drops the first keypress\n\nOn a rebuild the bootstrap timed out after boot: the Enter sent once the\nconsole went quiet produced no output, so no prompt ever came (#1493).\nPress Enter again every 10 seconds until the prompt shows or the boot\ndeadline passes; covered by a fake console that drops the first Enter.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-19T10:33:04Z",
          "tree_id": "7d84366796d0c541b51fce2c58a672c9cf4b6d6d",
          "url": "https://github.com/endavis/infrafoundry/commit/4f52dc4d76e88201778624a01acedafe229b9bc2"
        },
        "date": 1795084439748,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 97.54250725374438,
            "unit": "iter/sec",
            "range": "stddev: 0.0002129962087104053",
            "extra": "mean: 10.251940699029067 msec\nrounds: 103"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 15221.269928819567,
            "unit": "iter/sec",
            "range": "stddev: 0.00001532171128111255",
            "extra": "mean: 65.69754065701346 usec\nrounds: 17168"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "745f08a214a45ec8060db234e6957ff0cf40cf12",
          "message": "feat: add an openwrt provider driven by community.openwrt playbooks (merges PR #1496, addresses #1482)\n\n* feat: add an openwrt provider driven by community.openwrt playbooks\n\nManage an OpenWrt device through generated community.openwrt playbooks\nrun by a dedicated OpenWrtAnsibleRunner (#1482):\n\n- network.interface, dhcp.pool, dhcp.host and firewall.redirect\n  resources, staged with the uci module and matched without renaming\n  sections made in the vendor UI\n- plan and drift run the playbook with --check --diff and parse the\n  ansible.posix.json callback output\n- apply commits through an rpcd session with ubus uci apply rollback,\n  reconnects, then confirms; an unreachable device reverts by itself\n- management-path changes are refused unless confirmed\n- providers can declare Ansible collections; deps check and deps sync\n  report and install them\n- host-key checking is forced on over the environment\n- ADR-0028 and the provider docs\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* fix: replay staged openwrt changes into the rpcd session over ubus\n\nThe commit tail handed CLI-staged changes to the rpcd session by copying\nthem into /var/run/rpcd/uci-<session id>. On stock OpenWrt 25.12 rpcd no\nlonger names that directory after the session id and does not expose it,\nso apply committed nothing (#1482).\n\n- a packaged ucode helper replays cursor().changes() as ubus uci\n  add/set/delete calls on the session, maps anonymous sections, rebuilds\n  lists, refuses unsupported ops and reverts the CLI staging\n- the helper is named after the session id and removes itself before the\n  apply; the rescue reverts CLI and session staging\n- every connection checks the host key under the settings address\n  (HostKeyAlias), so the reconnect after a management-address change\n  stays strictly checked; the address must be a plain host name or IP\n- docs and ADR-0028 record the 25.12 finding and the live verification\n  on stock OpenWrt 25.12.6\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* test: add check-mode output recorded on stock openwrt as fixtures\n\nTwo ansible.posix.json documents recorded with --check --diff against\nstock OpenWrt 25.12.6, addresses and paths replaced with documentation\nvalues (#1482): a pool change, new lease and new port forward, and a LAN\naddress change that the management check must refuse without the flag.\nThe recording shows the collection reports an empty `before` for a\nsection matched with `find` in check mode, and full sections in the diff.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-19T10:40:29Z",
          "tree_id": "cde5cfb8e8103fb8b5d0a5aa897f75810657cbe5",
          "url": "https://github.com/endavis/infrafoundry/commit/745f08a214a45ec8060db234e6957ff0cf40cf12"
        },
        "date": 1795084904620,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 70.46075668494916,
            "unit": "iter/sec",
            "range": "stddev: 0.0004373480981440357",
            "extra": "mean: 14.192297202701003 msec\nrounds: 74"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12962.85330260542,
            "unit": "iter/sec",
            "range": "stddev: 0.0000047252386415564845",
            "extra": "mean: 77.14350973940351 usec\nrounds: 13707"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "63c3263f31c83b64c090b4636826b77cadeeaa2f",
          "message": "fix: see opnsense interface assignments whose device is absent (merges PR #1500, addresses #1499)\n\nInterfaceAssignmentService.list() read only interfaces/overview/interfacesInfo,\nwhich omits an assignment whose device does not currently exist (a stopped\nTailscale, OpenVPN or WireGuard tunnel). Plan then showed the existing\nassignment as an add and destroy skipped it, leaving it in config.xml.\n\nlist() now keeps the interfacesInfo rows unchanged and appends every\nlan/wan/optN assignment the controller's config-backed searchItem returns that\ninterfacesInfo lacks. Without the controller (a 404 or 403 from searchItem) it\nlogs a warning and falls back to interfacesInfo alone, so plan still needs only\nthe API. The two TestServiceList tests that asserted a single interfacesInfo\ncall now assert both calls, as approved.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-19T14:05:57Z",
          "tree_id": "b08a96baad766676f602dbda4bb6c53759a52da7",
          "url": "https://github.com/endavis/infrafoundry/commit/63c3263f31c83b64c090b4636826b77cadeeaa2f"
        },
        "date": 1795097216490,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 57.50155064626595,
            "unit": "iter/sec",
            "range": "stddev: 0.00053145803016603",
            "extra": "mean: 17.39083535593206 msec\nrounds: 59"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10824.548800469676,
            "unit": "iter/sec",
            "range": "stddev: 0.000005361795205173726",
            "extra": "mean: 92.38260350922064 usec\nrounds: 11342"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "5fbdea1a1b3bbe986359430cc446eee6010e04c5",
          "message": "docs: correct the stale tailscale endpoint verification comment (merges PR #1501, addresses #1498)\n\nThe subnet add, set and del actions and service/reconfigure were confirmed\nlive, so drop the \"ASSUMED\" note and point at the resource coverage doc.\n\nAddresses #1498\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-19T16:21:19Z",
          "tree_id": "6bda829a294430ce5dcf3cf87a4b323edc7542d8",
          "url": "https://github.com/endavis/infrafoundry/commit/5fbdea1a1b3bbe986359430cc446eee6010e04c5"
        },
        "date": 1795105357143,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 67.3157901509223,
            "unit": "iter/sec",
            "range": "stddev: 0.0009065808441367432",
            "extra": "mean: 14.855355597223111 msec\nrounds: 72"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13005.867627714444,
            "unit": "iter/sec",
            "range": "stddev: 0.000006230791767393323",
            "extra": "mean: 76.88837289632885 usec\nrounds: 13607"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "085ae3f608d4d33eafcc039d7ecbeaecb73b3e2c",
          "message": "fix: label drift on adopted managed resources as update, not create (merges PR #1502, addresses #1495)\n\ninfra drift detect planned through a direct runner without the\nenvironment's managed rows, so a resource an earlier apply adopted was\nlabelled create. DriftDetector now takes the state manager and passes the\nmanaged set to plan, as infra plan does.\n\nAddresses #1495\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-19T16:53:33Z",
          "tree_id": "2222af7af7db4baa814238701b259f1078f4c015",
          "url": "https://github.com/endavis/infrafoundry/commit/085ae3f608d4d33eafcc039d7ecbeaecb73b3e2c"
        },
        "date": 1795107276289,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 66.68619506421119,
            "unit": "iter/sec",
            "range": "stddev: 0.0014895166062429775",
            "extra": "mean: 14.995607397259871 msec\nrounds: 73"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13064.679274120575,
            "unit": "iter/sec",
            "range": "stddev: 0.000004781653637252696",
            "extra": "mean: 76.54225404376129 usec\nrounds: 13663"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "423d3229d78d5e60e0edd4a31f08f5fd6b48c96c",
          "message": "feat: export legacy opnsense filter rules to infrafoundry yaml (merges PR #1503, addresses #1497)\n\nAdd --include-legacy and --allow-partial to config migrate for the\nopnsense firewall.rules component. The legacy rules are read from the\nconfiguration backup (core/backup/download, read-only GET), parsed with\ndefusedxml, and mapped to the firewall.rules schema in document order.\nFields the schema cannot express are reported per rule, and the command\nexits non-zero unless --allow-partial is passed.\n\nAdd defusedxml as a runtime dependency (hardened parsing of the\ndownloaded config.xml) and types-defusedxml to the dev extra. Document\nthe migration guide, the relation to the GUI-only migration page and the\nmeasured cutover order; amend ADR-0015.\n\nAddresses #1497\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-19T17:08:27Z",
          "tree_id": "00b53a3b08c77b96d7b51508c631801e4462eb3e",
          "url": "https://github.com/endavis/infrafoundry/commit/423d3229d78d5e60e0edd4a31f08f5fd6b48c96c"
        },
        "date": 1795108177371,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 73.2810327839078,
            "unit": "iter/sec",
            "range": "stddev: 0.0006324500649585616",
            "extra": "mean: 13.646095886077573 msec\nrounds: 79"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 14373.547203365466,
            "unit": "iter/sec",
            "range": "stddev: 0.000004516842849923541",
            "extra": "mean: 69.57224864895264 usec\nrounds: 15729"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "269b5dac1377d0b854b3e2d7f0bac7a84c533ce7",
          "message": "fix: give each package loader test its own blueprints directory (merges PR #1505, addresses #1504)\n\nThe package loader tests pointed BlueprintResolver.blueprints_dir and the\n_create_blueprint helper at temp_dir.parent / \"blueprints\", which is one\ndirectory in the system temp dir shared by every test and xdist worker.\nParallel runs could read a manifest another test was writing, and the\ndirectory was never cleaned up. Use temp_dir / \"blueprints\" instead.\n\nAddresses #1504\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-19T17:19:22Z",
          "tree_id": "fc114d5388586e0fd70b41ec3fc9ceeabccf4791",
          "url": "https://github.com/endavis/infrafoundry/commit/269b5dac1377d0b854b3e2d7f0bac7a84c533ce7"
        },
        "date": 1795108840269,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 49.94579950387842,
            "unit": "iter/sec",
            "range": "stddev: 0.00016249355429077028",
            "extra": "mean: 20.02170372550243 msec\nrounds: 51"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7946.854161835709,
            "unit": "iter/sec",
            "range": "stddev: 0.000008291095392222983",
            "extra": "mean: 125.83595717692165 usec\nrounds: 8430"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "c5c62c3bb649a81fd205682179275f45ea54004a",
          "message": "fix: skip the empty legacy rule placeholder in the legacy rule export (merges PR #1507, addresses #1506)\n\nOPNsense leaves an empty <rule/> under <filter> once every legacy filter\nrule is deleted. parse_legacy_rules treated it as a rule without an\ninterface, so config migrate --include-legacy reported it as unexportable\nand exited 1 on a box whose legacy cutover was complete. Elements with no\nchildren are now skipped silently. They still count toward the rule\nnumber used in reports, so a reported rule keeps its document position.\n\nAddresses #1506\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-19T18:59:26Z",
          "tree_id": "1290fb11845a8cb837e5e8e9014fde86f7370662",
          "url": "https://github.com/endavis/infrafoundry/commit/c5c62c3bb649a81fd205682179275f45ea54004a"
        },
        "date": 1795114852913,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 101.7693300041072,
            "unit": "iter/sec",
            "range": "stddev: 0.0009245576495155011",
            "extra": "mean: 9.826143101852415 msec\nrounds: 108"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 16809.426462531716,
            "unit": "iter/sec",
            "range": "stddev: 0.0000026474248810508035",
            "extra": "mean: 59.49042950567078 usec\nrounds: 18044"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "6a3b741f1c94f434b4d28aa5d1657f09b7adb76a",
          "message": "fix: let config migrate export radvd, system.firmware and operator-set tunables (merges PR #1511, addresses #1508)\n\n* fix: register radvd, system.firmware and system.tuning config migrate extractors\n\nEach service already implements export_to_yaml(), but the types were\nmissing from _register_extractors(), so `config migrate -p opnsense`\nrejected them as unsupported components. system.tuning already exports\nonly tunables that differ from the defaults.\n\nAddresses #1508\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* fix: skip empty-value tunables in the system.tuning export\n\nOPNsense treats an empty tunable value as \"use the default\", so those\nrows are not operator settings and only add noise to the exported YAML.\n\nAddresses #1508\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* fix: export only stored tunables from the system.tuning export\n\ncore/tunables/get returns a static child (key md5(tunable)) for every\nshipped tunable that is not stored in config; its value is the current\nkernel value, not an operator setting. Skip those rows, and stored rows\nwhose value is empty, the deprecated \"default\", or the shipped default.\n\nAddresses #1508\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-19T22:23:07Z",
          "tree_id": "bc05e742c5a23f3d3a6f69dde498883995049d96",
          "url": "https://github.com/endavis/infrafoundry/commit/6a3b741f1c94f434b4d28aa5d1657f09b7adb76a"
        },
        "date": 1795127073993,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 71.84396247072267,
            "unit": "iter/sec",
            "range": "stddev: 0.00036014622707073644",
            "extra": "mean: 13.919054094594415 msec\nrounds: 74"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12873.009674677482,
            "unit": "iter/sec",
            "range": "stddev: 0.000005313693792961475",
            "extra": "mean: 77.68191163307378 usec\nrounds: 13625"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "cea35fadca4681180628278a793ea5130cd911de",
          "message": "feat: export legacy opnsense outbound nat rules with --include-legacy (merges PR #1512, addresses #1509)\n\nExtend --include-legacy to config migrate -c firewall.nat. Rules from the\nlegacy Outbound NAT page (<nat><outbound><rule> in config.xml) are not listed\nby the firewall/source_nat API, so the export omitted them. They are now read\nfrom the config backup and mapped to nat_rules (kind: outbound) entries.\nAn empty legacy target maps to <interface>ip, sequences follow the highest\nlive outbound sequence, empty <rule/> placeholders are skipped, and\nunmappable elements are reported with --allow-partial as for filter rules.\n\nAddresses #1509\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-20T08:56:09Z",
          "tree_id": "23ea2c80d1d263ec529f0759ffb702d97e8079ed",
          "url": "https://github.com/endavis/infrafoundry/commit/cea35fadca4681180628278a793ea5130cd911de"
        },
        "date": 1795165042024,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 104.29610900217459,
            "unit": "iter/sec",
            "range": "stddev: 0.00006723941688859565",
            "extra": "mean: 9.588085399994643 msec\nrounds: 110"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 15992.501300272246,
            "unit": "iter/sec",
            "range": "stddev: 0.000014353943939151806",
            "extra": "mean: 62.52930553039734 usec\nrounds: 17648"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "0e9b52c71226be2bce40660e2d9811d3ff6c0784",
          "message": "feat: mint the opnsense tailscale pre-auth key from an oauth client at apply time (merges PR #1513, addresses #1510)\n\nAdd a tailscale.auth.mint block. When the node is not Running, apply gets an\nOAuth token, creates a single-use tagged pre-auth key, writes it, reconfigures\nand polls status, with the documented recovery. A Running node mints nothing.\nThe key is never logged, planned or stored. mint excludes pre_auth_key.\n\nAddresses #1510\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-20T09:10:01Z",
          "tree_id": "0e1c3237081ebd653800985ab1896b904c332d2f",
          "url": "https://github.com/endavis/infrafoundry/commit/0e9b52c71226be2bce40660e2d9811d3ff6c0784"
        },
        "date": 1795165896113,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 62.30295449448815,
            "unit": "iter/sec",
            "range": "stddev: 0.0004885058799632044",
            "extra": "mean: 16.050603187501622 msec\nrounds: 64"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10842.066827631006,
            "unit": "iter/sec",
            "range": "stddev: 0.00000873315338104265",
            "extra": "mean: 92.23333667815994 usec\nrounds: 12457"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "d0893053f7f2a1b5d6d729933cffaba08c149cf5",
          "message": "fix: make the tailscale mint key description valid and surface api errors (merges PR #1515, addresses #1514)\n\nThe mint key description contained a '.', which the Tailscale API rejects,\nso every mint failed with HTTP 400. Use letters, spaces and hyphens only,\npinned by a test.\n\nToken and key-create errors now append the API's error message, with any\ntskey-* token redacted, instead of the bare HTTP status.\n\nAddresses #1514\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-20T13:08:14Z",
          "tree_id": "700537088984e5f2206a584d9c2b17d96eb0354b",
          "url": "https://github.com/endavis/infrafoundry/commit/d0893053f7f2a1b5d6d729933cffaba08c149cf5"
        },
        "date": 1795180150352,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 76.4437755529116,
            "unit": "iter/sec",
            "range": "stddev: 0.0007132140159549192",
            "extra": "mean: 13.081509812500514 msec\nrounds: 80"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 14357.962831821234,
            "unit": "iter/sec",
            "range": "stddev: 0.0000041028626216343014",
            "extra": "mean: 69.6477635242043 usec\nrounds: 15879"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "00158f5e13301122b363f5ed79c17350ba331918",
          "message": "docs: record the live verification of tailscale.auth.mint (merges PR #1517, addresses #1516)\n\nThe provider guide and the coverage doc still said mint had not been run\nlive. Record the #1510 live test and that the auth_keys-only scope is still\nunverified. Also correct the error-content sentence after #1514, which\nadded the API's message (with tskey- tokens redacted) to failures.\n\nAddresses #1516\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-20T13:26:21Z",
          "tree_id": "48c96d36fbe24d3d01b74431a6bf4025207d5cbc",
          "url": "https://github.com/endavis/infrafoundry/commit/00158f5e13301122b363f5ed79c17350ba331918"
        },
        "date": 1795181268168,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 70.16821609450768,
            "unit": "iter/sec",
            "range": "stddev: 0.0005522647783225978",
            "extra": "mean: 14.251466770269987 msec\nrounds: 74"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12820.660873403891,
            "unit": "iter/sec",
            "range": "stddev: 0.000004603727272994399",
            "extra": "mean: 77.99909925661262 usec\nrounds: 13722"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "9133dd9f6c691b34c5e5f86f31df2a6a0e94aca5",
          "message": "feat: add an oci compartment resource type (merges PR #1519, addresses #1518)\n\nAdd a `compartment` resource type to the OCI provider, rendered as\noci_identity_compartment, with an optional parent (resource name or\nOCID, default the tenancy root) and enable_delete (default false).\nvcn, subnet and instance take an optional `compartment` (name or OCID)\nand otherwise fall back to provider_settings.oci.compartment_ocid, so\nexisting configs render unchanged. compartment_ocid is now optional when\nevery resource names a compartment.\n\nThe validator reports unknown references, missing descriptions, parent\ncycles and resources with no compartment at all; infra doctor checks\nthat the configured region is the tenancy's home region. The k3s-cluster\nblueprint gains a `compartment` input.\n\nAddresses #1518\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-20T15:10:55Z",
          "tree_id": "11ac7e7afb7cfe2a74029580693597cf0aa822d8",
          "url": "https://github.com/endavis/infrafoundry/commit/9133dd9f6c691b34c5e5f86f31df2a6a0e94aca5"
        },
        "date": 1795187511267,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 48.992677833927225,
            "unit": "iter/sec",
            "range": "stddev: 0.0005344982744311898",
            "extra": "mean: 20.411213352937082 msec\nrounds: 51"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7874.683982803366,
            "unit": "iter/sec",
            "range": "stddev: 0.00001216805097868782",
            "extra": "mean: 126.98922295596715 usec\nrounds: 8477"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "88fd29bad2426077192097a26c4410d0531c632e",
          "message": "feat: ship the k3s ansible roles with the k3s-cluster blueprint (merges PR #1523, addresses #1522)\n\nThe OCI k3s-install script loaded the k3s-server and k3s-agent roles from\n${INFRAFOUNDRY_CONFIG_DIR}/roles, which is the env directory and never has\nthem, so k3s-install failed on any config repo that had not copied the\nroles in.\n\nMove both roles into blueprints/k3s-cluster/roles/ and the playbook into\nplaybooks/k3s.yml, so a roles/ next to the playbook cannot shadow an\noverride. The script uses the blueprint roles by default and puts\n<env>/roles first when it exists (local runs only). Jumphost runs now\nwork because the roles travel with the blueprint, and the script's\nBLUEPRINT_DIR fallback resolves to the blueprint root. Docs state that\nINFRAFOUNDRY_CONFIG_DIR is <config>/envs/<env>.\n\nAddresses #1522\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-20T15:51:41Z",
          "tree_id": "42aa4baf619d3f559034d9b7d2f39f1e1bd81ef2",
          "url": "https://github.com/endavis/infrafoundry/commit/88fd29bad2426077192097a26c4410d0531c632e"
        },
        "date": 1795189967477,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 77.74705214277857,
            "unit": "iter/sec",
            "range": "stddev: 0.00036144725693233406",
            "extra": "mean: 12.86222399999874 msec\nrounds: 79"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13599.660406924153,
            "unit": "iter/sec",
            "range": "stddev: 0.000007751989037610217",
            "extra": "mean: 73.53124784578138 usec\nrounds: 15667"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "2375193bed29a40280e4c06f49424341812e5ee1",
          "message": "fix: remove the k3s-cluster tailscale-cleanup destroy handler (merges PR #1527, addresses #1525)\n\nThe OCI k3s-cluster blueprint's before_destroy tailscale-cleanup handler\nrequired TAILSCALE_API_KEY, which nothing sets (nodes enrol through an\nOAuth client), and filtered devices by a k3s- hostname prefix that the\nblueprint's own node names do not match.\n\nThe framework's destroy path already removes the tailnet devices of\ninstances with a tailscale: OAuth block, matching on hostname and tag. A\ndestroy of an OCI k3s package printed \"Removed tailnet device\" for each\nnode, while the handler failed on the missing key. Remove the handler and\nits script, and update the blueprint README, the OCI k3s example and the\nscript portability doc.\n\nAddresses #1525\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-20T16:23:28Z",
          "tree_id": "7f67a38bb33c16130211e0484f815c31e076947c",
          "url": "https://github.com/endavis/infrafoundry/commit/2375193bed29a40280e4c06f49424341812e5ee1"
        },
        "date": 1795191889768,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 46.77019771083846,
            "unit": "iter/sec",
            "range": "stddev: 0.00040293902102713137",
            "extra": "mean: 21.381136897958022 msec\nrounds: 49"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7819.365582067876,
            "unit": "iter/sec",
            "range": "stddev: 0.000008517842385172496",
            "extra": "mean: 127.88761306841779 usec\nrounds: 8402"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "2fb3d983fd6b7a22e03478cd7cfad4abddf801fd",
          "message": "fix: run pending on_create handlers on the next apply after a failed create (merges PR #1528, addresses #1524)\n\nRecord an on_create obligation in an append-only ledger of deployment_events\nrows when terraform creates a resource, before the runner failure is raised,\nand clear it only when the handlers run without an aborting result. The next\napply runs pending resource-level handlers and folds pending package-level\nnames into the aggregate resource_created event. No state schema change.\n\nAddresses #1524\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-20T16:34:49Z",
          "tree_id": "3326a1bf140f76fd071cc34403db7a58befeba5f",
          "url": "https://github.com/endavis/infrafoundry/commit/2fb3d983fd6b7a22e03478cd7cfad4abddf801fd"
        },
        "date": 1795192565398,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 92.68069657907319,
            "unit": "iter/sec",
            "range": "stddev: 0.0019031988812649079",
            "extra": "mean: 10.789733319999613 msec\nrounds: 100"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 15836.511394201847,
            "unit": "iter/sec",
            "range": "stddev: 0.000005376814327170427",
            "extra": "mean: 63.14522025135698 usec\nrounds: 16631"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "b9f32c565094279c78f2f08e96d1a946797cc45e",
          "message": "fix: wait for k3s nodes to join the tailnet instead of probing ssh in preflight (merges PR #1529, addresses #1526)\n\nThe OCI post-terraform script ran a one-shot remote ssh probe in Phase 0.\nOn first create the nodes have not joined the tailnet yet, so the name does\nnot resolve and the handler always failed before the wait loop.\n\nPhase 0 now checks only the local ssh-agent. Phase 1 keeps waiting on\nresolution, refused and timeout errors, and fails fast on authentication\nand host-key errors. Also fixes the EXIT trap dropping the inventory file\ncleanup.\n\nAddresses #1526\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-20T16:39:06Z",
          "tree_id": "634120fbe40c16e9c7b21cb2a018e55c09f271c2",
          "url": "https://github.com/endavis/infrafoundry/commit/b9f32c565094279c78f2f08e96d1a946797cc45e"
        },
        "date": 1795192822038,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 78.06175899777458,
            "unit": "iter/sec",
            "range": "stddev: 0.0003320467416231016",
            "extra": "mean: 12.810369800000387 msec\nrounds: 80"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 14293.679396914538,
            "unit": "iter/sec",
            "range": "stddev: 0.000004483452320672409",
            "extra": "mean: 69.96099270394032 usec\nrounds: 15899"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "51c87e2787eb42e3861eca30b03ada4cbc103144",
          "message": "fix: fail fast when a tailscale ssh policy denies the k3s install (merges PR #1532, addresses #1530)\n\n* fix: fail fast when a tailscale ssh policy denies the k3s ssh wait\n\nwait_for_ssh kept polling for the full timeout when the tailnet policy\nrefused the session. Add the denial text to the fast-fail patterns with\nan error pointing at the policy's ssh rules, test it, and document the\nrequired ssh rule in the k3s-cluster blueprint README.\n\nAddresses #1530\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* test: check the host in the tailscale-deny test with a regex\n\nCodeQL flagged `\"ctl.example.net\" in result.stderr` as incomplete URL\nsubstring sanitization; the test only checks that the error names the\nhost. Use a word-bounded regex instead, with the same meaning.\n\nAddresses #1530\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-20T17:25:55Z",
          "tree_id": "f8edad4a00b47c2ee8e5235bbcfc7573a3c1d84b",
          "url": "https://github.com/endavis/infrafoundry/commit/51c87e2787eb42e3861eca30b03ada4cbc103144"
        },
        "date": 1795195626635,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 49.56207051672115,
            "unit": "iter/sec",
            "range": "stddev: 0.0002894051413312768",
            "extra": "mean: 20.176719607842493 msec\nrounds: 51"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7912.148895861706,
            "unit": "iter/sec",
            "range": "stddev: 0.000009470140894731374",
            "extra": "mean: 126.38791473237193 usec\nrounds: 8315"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "3a1f48b4c0f0bb5f27d83165b6929b45cec3c2ad",
          "message": "fix: fire package-level on_create handlers under infra apply --parallel (merges PR #1533, addresses #1531)\n\napply_parallel never emitted the aggregate RESOURCE_CREATED event, so\npackage-level on_create handlers (those with requires) never ran, and\npending package obligations were neither recorded nor retried.\n\nExtract the aggregate block of apply_serial into _emit_aggregate_created\nand call it from both apply paths. apply_parallel also records package\npending entries now. Remove the docs caveat.\n\nThe existing test test_apply_parallel_records_no_package_pending asserted\nthe old behaviour; it is renamed and inverted. The inversion was approved\nby the maintainer. It also aborts the aggregate event, because a\nper-resource abort is swallowed into an error result under parallel apply.\n\nAddresses #1531\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-20T17:33:36Z",
          "tree_id": "668df28f0e6a2bce195ebd33ec0de134e365e54d",
          "url": "https://github.com/endavis/infrafoundry/commit/3a1f48b4c0f0bb5f27d83165b6929b45cec3c2ad"
        },
        "date": 1795196092641,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 100.18640893160061,
            "unit": "iter/sec",
            "range": "stddev: 0.0007656803512610298",
            "extra": "mean: 9.981393790476323 msec\nrounds: 105"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 16124.915271180453,
            "unit": "iter/sec",
            "range": "stddev: 0.0000043031025151769006",
            "extra": "mean: 62.01582973817345 usec\nrounds: 17755"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "6e9fa9146aaea6614830966c691f2bb9dd6f70b9",
          "message": "fix: validate oci subnet cidrs against their vcn and fix k3s defaults (merges PR #1534, addresses #1521)\n\nThe k3s-cluster blueprint defaulted worker_subnet_cidr to a range outside\nthe default VCN, and nothing caught it before apply, which failed after\ncreating part of the stack.\n\n- blueprint: worker_subnet_cidr defaults to 192.0.2.128/25, beside the\n  192.0.2.0/25 control subnet in the 192.0.2.0/24 VCN\n- OCI validator: offline ERROR when a subnet's cidr_block is outside its\n  VCN's cidr_block, or when two subnets of one VCN overlap\n- example config and docs updated to match\n- tests for the validator and for the blueprint defaults; three existing\n  tests that pinned the out-of-VCN CIDR now use valid ranges (approved)\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-20T18:18:10Z",
          "tree_id": "da40725dbcbc625a1390f7eab922924edbecef04",
          "url": "https://github.com/endavis/infrafoundry/commit/6e9fa9146aaea6614830966c691f2bb9dd6f70b9"
        },
        "date": 1795198764132,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 49.44311204952066,
            "unit": "iter/sec",
            "range": "stddev: 0.0006096523588831734",
            "extra": "mean: 20.225264117647605 msec\nrounds: 51"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 8000.561540007423,
            "unit": "iter/sec",
            "range": "stddev: 0.00000800931155020901",
            "extra": "mean: 124.9912265532142 usec\nrounds: 8466"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "816e7402e4b08a66d81552ac34f51a3d5f5071c0",
          "message": "feat: let the kubernetes provider take secret values from sops (merges PR #1537, addresses #1535)\n\nSecret and Helm values in the kubernetes provider had to be written\nliterally in config YAML and were rendered into the generated .tf files.\nThey can now name a dotted secret reference, reusing the terraform_secrets\nbridge the aws, oci and proxmox providers already use.\n\n- secrets: string_data_secrets and data_secrets map a key to a ref and\n  render as sensitive variables in data / binary_data\n- helm_releases: a set_sensitive entry takes value_secret instead of value\n- the refs fold into terraform_secrets, declare sensitive variables and\n  are injected through TF_VAR_* at apply\n- offline validation reports malformed entries, unresolved refs, and\n  data_secrets values that are not base64 (never printing the value)\n- docs for the kubernetes provider and the validation reference\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-20T19:03:38Z",
          "tree_id": "13259ed212229d9d83ed6be763962d5b3046f915",
          "url": "https://github.com/endavis/infrafoundry/commit/816e7402e4b08a66d81552ac34f51a3d5f5071c0"
        },
        "date": 1795201507091,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 72.93745843130885,
            "unit": "iter/sec",
            "range": "stddev: 0.0004218164171102928",
            "extra": "mean: 13.710376279998588 msec\nrounds: 75"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12833.962101688161,
            "unit": "iter/sec",
            "range": "stddev: 0.000006082301729251653",
            "extra": "mean: 77.91826032184258 usec\nrounds: 13733"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "a105dc555e346d5e2f013f10c1de1003651b43ec",
          "message": "feat: add a tailscale oauth_client resource whose credentials other providers can consume (merges PR #1538, addresses #1536)\n\nfeat: add a tailscale oauth_client whose credentials other providers can consume\n\nA tailscale OAuth client can now be created by InfraFoundry and its\nsecret handed to a kubernetes secret or Helm value with no manual copy.\n\noauth_client resource type:\n- renders tailscale_oauth_client (description, scopes, tags), depending on\n  the ACL; tags are checked against tagOwners as tailnet_key does\n- sensitive outputs oauth_client_<name>_id and oauth_client_<name>_secret\n- the existing resource-type list test gains oauth_client (approved)\n\noutput references:\n- a kubernetes secret or Helm value can reference another provider's\n  Terraform output as outputs.<provider>.<output>\n- the runner reads the producer's outputs with `terraform output -json`\n  and injects them as TF_VAR_* for that one call; values are never logged\n  or written to the config repo or generated files\n- a reference orders the producer before the consumer on apply (reversed\n  on destroy) through a stable topological provider sort\n- apply fails on a missing output (IF-DEPENDENCY-003); plan, destroy and\n  validate use a masked placeholder and warn\n- only the kubernetes provider accepts these refs, and not in data_secrets\n- a protocol-only provider without the new hook has no output refs\n- ADR-0029 records the design; the SOPS write-back alternative is rejected\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-20T19:27:02Z",
          "tree_id": "1676714870deaf48ebec48e9e0f9af7057f37680",
          "url": "https://github.com/endavis/infrafoundry/commit/a105dc555e346d5e2f013f10c1de1003651b43ec"
        },
        "date": 1795202894074,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 55.65580723281905,
            "unit": "iter/sec",
            "range": "stddev: 0.000148051124554858",
            "extra": "mean: 17.96757696491232 msec\nrounds: 57"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9920.102950324072,
            "unit": "iter/sec",
            "range": "stddev: 0.00000690401958441141",
            "extra": "mean: 100.8054054486735 usec\nrounds: 10608"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "50d5eb2f04d849a7b319b6d9b977b0f481250d7d",
          "message": "feat: support several kubernetes clusters per environment as provider instances (merges PR #1540, addresses #1539)\n\n* refactor: make the provider-instance machinery generic\n\nPrepares provider instances for more than one provider family (#1539).\nBehaviour is unchanged for OPNsense firewalls; all existing tests pass\nunmodified.\n\n- INSTANCE_SETTINGS becomes an InstanceSpec registry (map key, primary\n  key, selector key, noun); messages are built from it, so the OPNsense\n  wording is byte-identical\n- the settings merge, primary check, settings-shape validation and\n  entry/file/manifest selection move from providers/opnsense/firewalls.py\n  into core/provider_instances.py; firewalls.py wraps them and keeps the\n  HA backup checks\n- a package manifest's firewall: now stamps only opnsense resources\n- the CLI -P expansion helper is generic over the instance family\n- tests for the new generic helpers\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* feat: support several kubernetes clusters per environment as provider instances\n\nAn environment can now describe more than one Kubernetes cluster. The\nprimary keeps the provider id `kubernetes`; every other cluster is\n`kubernetes@<name>` with its own generated directory, Terraform state,\napply batch and validation, as OPNsense firewalls are (ADR-0024).\n\n- provider_settings.kubernetes.clusters maps a name to kubeconfig_path\n  and an optional context, with primary; the flat kubeconfig_path shape\n  is unchanged and keeps its state\n- a resource picks its cluster by its own cluster: key, then a file-level\n  cluster:, then the package manifest's cluster:, then the primary, so a\n  blueprint package can be pinned to a cluster\n- infra plan/apply/destroy/doctor take --cluster; -P kubernetes covers\n  every cluster\n- with clusters: declared, KUBECONFIG is ignored for every cluster (with a\n  warning) so the shell cannot retarget the primary\n- kubeconfig context now reaches Terraform (config_context), matching\n  what validation already used\n- outputs.* references resolve into a non-primary cluster's resources\n- ADR-0030 records the decision\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-20T20:02:01Z",
          "tree_id": "ddce3f98ba4d0c1e54cdc3985a6026c9cc83f994",
          "url": "https://github.com/endavis/infrafoundry/commit/50d5eb2f04d849a7b319b6d9b977b0f481250d7d"
        },
        "date": 1795204972034,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 105.42711064379543,
            "unit": "iter/sec",
            "range": "stddev: 0.0003795580342228004",
            "extra": "mean: 9.485226275228968 msec\nrounds: 109"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 17147.908575951074,
            "unit": "iter/sec",
            "range": "stddev: 0.0000026884252105726893",
            "extra": "mean: 58.31614949256499 usec\nrounds: 17827"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "2155416f109d3dc6b1d555536616226c62131da8",
          "message": "fix: attach a vcn's security list to its subnets that set none (merges PR #1543, addresses #1542)\n\nA VCN's security_list was created but never attached: a subnet only got\nsecurity_list_ids when it set security_list_id itself, so it fell back to\nthe VCN's default security list and the declared rules never applied. In\nthe k3s-cluster blueprint this blocked flannel VXLAN and kubelet traffic\nbetween nodes.\n\nA subnet with no security_list_id now uses its VCN's security list when\nthe VCN declares one; an explicit security_list_id still wins.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-20T20:26:29Z",
          "tree_id": "735ffdc07c81bad5f861eaa279e9c2e47bcd4ceb",
          "url": "https://github.com/endavis/infrafoundry/commit/2155416f109d3dc6b1d555536616226c62131da8"
        },
        "date": 1795206466114,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 68.04909534911961,
            "unit": "iter/sec",
            "range": "stddev: 0.0009054371047388964",
            "extra": "mean: 14.695272506851007 msec\nrounds: 73"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13096.037627310403,
            "unit": "iter/sec",
            "range": "stddev: 0.000004516564763140558",
            "extra": "mean: 76.35897425299127 usec\nrounds: 13788"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "db826a216633d6ab31a62ac953998e6eb111a528",
          "message": "fix: keep an explicit config.name in the resource-centric loader (merges PR #1546, addresses #1544)\n\nThe loader overwrote config.name with the entry's top-level name, so a\nDeployment and a Service could not share an object name. Set it only\nwhen the entry's config has none, add tests, and document that a\ndiffering object name needs the resource-centric format.\n\nAddresses #1544\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-20T20:48:26Z",
          "tree_id": "1ac065d28cbb62a28851d3ac9c6de48c8d3ff248",
          "url": "https://github.com/endavis/infrafoundry/commit/db826a216633d6ab31a62ac953998e6eb111a528"
        },
        "date": 1795207777440,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 49.03880187057295,
            "unit": "iter/sec",
            "range": "stddev: 0.0002493242907769787",
            "extra": "mean: 20.392015340001137 msec\nrounds: 50"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7843.9907552787545,
            "unit": "iter/sec",
            "range": "stddev: 0.000009813545347207621",
            "extra": "mean: 127.4861267942 usec\nrounds: 8360"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "4f2ff3c5476024d97cd09b8ac748766ba5734f71",
          "message": "feat: add oci object storage buckets and scoped iam access keys (merges PR #1547, addresses #1545)\n\nAdd bucket, iam_user, iam_group, iam_policy and customer_secret_key\nresource types to the oci provider, with a lifecycle policy per bucket,\ngroup memberships, offline validation and an objectstorage_namespace\noutput. Customer secret key id and secret are sensitive outputs consumed\nthrough outputs.oci.* references (ADR-0029). Documented in\ndocs/providers/oci.md.\n\nAddresses #1545\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-20T20:58:59Z",
          "tree_id": "fe5f174255542fa74728b1dc2d27c26c41b9323c",
          "url": "https://github.com/endavis/infrafoundry/commit/4f2ff3c5476024d97cd09b8ac748766ba5734f71"
        },
        "date": 1795208422183,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 45.32515980697202,
            "unit": "iter/sec",
            "range": "stddev: 0.0009472045369909611",
            "extra": "mean: 22.06280141666876 msec\nrounds: 48"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7636.267260039635,
            "unit": "iter/sec",
            "range": "stddev: 0.000014007595857247154",
            "extra": "mean: 130.95403368514496 usec\nrounds: 8342"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "1abd42aeb160dc8313aad398fe76db2b80384670",
          "message": "feat: support volumes, secret env and update strategy in kubernetes deployments (merges PR #1549, addresses #1548)\n\nDeployments now render what jobs and cronjobs already support:\n- container command and args;\n- env value_from with secret_key_ref or config_map_key_ref;\n- volume_mounts;\n- pod volumes (persistent_volume_claim, secret, config_map with optional\n  items, empty_dir);\n- strategy.type.\n\nExisting deployment configs render byte-for-byte as before, pinned by a\ngolden file generated from the previous template.\n\nOffline validation, scoped to deployments, rejects:\n- a mount that names an undeclared volume;\n- an env entry with both or neither of value and value_from;\n- a strategy.type other than RollingUpdate or Recreate.\n\nThe deployments -> persistentvolumeclaims dependency edge already existed;\nit is now covered by a test and shown in the docs diagram.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-20T21:12:11Z",
          "tree_id": "d7c5f6b4e592faf8294d8a3c6317179e04a6d14d",
          "url": "https://github.com/endavis/infrafoundry/commit/1abd42aeb160dc8313aad398fe76db2b80384670"
        },
        "date": 1795209219482,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 59.38932423037377,
            "unit": "iter/sec",
            "range": "stddev: 0.00047892972179681514",
            "extra": "mean: 16.838043081968006 msec\nrounds: 61"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10791.375931458897,
            "unit": "iter/sec",
            "range": "stddev: 0.0000054446208038372375",
            "extra": "mean: 92.66658916819043 usec\nrounds: 11854"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "52ce68e45f18873d02b0a2c9d3f6dae327241e9d",
          "message": "fix: render the kubernetes cronjob timezone as timezone, not time_zone (merges PR #1551, addresses #1550)\n\nThe cronjob template rendered config.timezone as `time_zone`, which the\nkubernetes_cron_job_v1 spec does not accept, so terraform plan failed for\nany cronjob with a timezone. Render it as `timezone`, correct the docs, and\nadd regression tests for both the set and unset cases.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-20T21:38:23Z",
          "tree_id": "4301d19a5f90755cb83bf25e3abd4cf7547cb445",
          "url": "https://github.com/endavis/infrafoundry/commit/52ce68e45f18873d02b0a2c9d3f6dae327241e9d"
        },
        "date": 1795210773067,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 55.612152479934906,
            "unit": "iter/sec",
            "range": "stddev: 0.00021342456853546145",
            "extra": "mean: 17.981681258620657 msec\nrounds: 58"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10705.52989589075,
            "unit": "iter/sec",
            "range": "stddev: 0.0000053167106801012146",
            "extra": "mean: 93.40966862218035 usec\nrounds: 11250"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "93488a172b885d98ed2466e627f2d20174b33f18",
          "message": "feat: support email on oci iam_user for identity domain tenancies (merges PR #1553, addresses #1552)\n\nTenancies that use Identity Domains reject a user without a primary\nemail (\"The primary email must be specified.\"), so iam_user could not be\ncreated there. Add an optional email field, rendered only when set,\nvalidated as a non-empty string containing \"@\", and documented with the\nIdentity Domains requirement. Users without email render as before.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-20T21:49:48Z",
          "tree_id": "11b83b1a55faab4752a43dacb36d63122c17c5eb",
          "url": "https://github.com/endavis/infrafoundry/commit/93488a172b885d98ed2466e627f2d20174b33f18"
        },
        "date": 1795211467057,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 43.205905120420596,
            "unit": "iter/sec",
            "range": "stddev: 0.002698731475992211",
            "extra": "mean: 23.144984399999657 msec\nrounds: 50"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7717.801033455976,
            "unit": "iter/sec",
            "range": "stddev: 0.000009655061662237204",
            "extra": "mean: 129.5705856713706 usec\nrounds: 8235"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "4e7cb6cbedafa1218561b3810e6adaebdde748c7",
          "message": "fix: isolate k3s cluster dns from the node's tailscale dns in the k3s-cluster blueprint (merges PR #1555, addresses #1554)\n\nOn nodes that accept Tailscale DNS, kubelet hands CoreDNS the systemd-resolved\nupstreams (MagicDNS plus the platform resolver) and search domains. MagicDNS\nreturns SERVFAIL for the VCN domain, and musl stops on SERVFAIL, so Alpine-based\npods could not resolve external names.\n\nAdd a standalone, idempotent k3s-dns role and playbook:\n- it writes /etc/rancher/k3s/resolv.conf with only the platform resolver and\n  search domain, plus a config.yaml.d drop-in setting resolv-conf;\n- it restarts k3s or k3s-agent only when a file changed, then restarts CoreDNS\n  only if any node changed;\n- it never installs or uninstalls k3s and never touches /var/lib/rancher.\n\nIt runs at the end of k3s.yml on create, and from a new OCI after_apply handler\n(scripts/oci/k3s-dns.sh) on every later apply, so existing clusters are fixed\nwithout being recreated.\n\nNew OCI inputs:\n- k3s_dns_nameservers, default [\"169.254.169.254\"]; [] disables the step;\n- k3s_dns_search, default [], meaning <vcn_dns_label>.oraclevcn.com.\n\nValues are validated before they reach resolv.conf. The on_create inventory\nmoves to a shared k3s-lib.sh and stays byte-identical, pinned by a golden test.\nProxmox is not wired.\n\nThe events test now expects the two after_apply handlers k3s-dns and\nverify-cluster (approved change).\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-20T22:33:22Z",
          "tree_id": "cc094df49b4e3b364a8041fafcc5d1513c4a5cad",
          "url": "https://github.com/endavis/infrafoundry/commit/4e7cb6cbedafa1218561b3810e6adaebdde748c7"
        },
        "date": 1795214063367,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 69.6564095215007,
            "unit": "iter/sec",
            "range": "stddev: 0.0006220189744055452",
            "extra": "mean: 14.356180671232156 msec\nrounds: 73"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12437.95057693218,
            "unit": "iter/sec",
            "range": "stddev: 0.000011059651549898383",
            "extra": "mean: 80.3990974087509 usec\nrounds: 13777"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "dc24e1f9322ef8c3cb7ef08d6c6b7b3c4f3f4c40",
          "message": "fix: wait on the real kubernetes node name in the k3s-dns role (merges PR #1558, addresses #1556)\n\nAfter restarting k3s-agent, the role waited on node/<inventory_hostname>. k3s\nregisters a node under its node-name setting or the machine hostname, which can\ndiffer from the inventory name (on OCI, the hostname label). The wait then\nfailed, later workers were skipped and CoreDNS was not restarted.\n\nLook up the node name on the worker first: node-name from the k3s config and\nits drop-ins, then --node-name from the unit, then the hostname. Wait on that\nname from the control node. Add a k3s_dns_bin var (defaulting to the install\nmarker) so tests can stub the k3s binary, and tag the restart task.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-20T22:52:58Z",
          "tree_id": "90ecf333e9104d72780369c8b45ea9dcd9a3b439",
          "url": "https://github.com/endavis/infrafoundry/commit/dc24e1f9322ef8c3cb7ef08d6c6b7b3c4f3f4c40"
        },
        "date": 1795215252061,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 54.254717004481016,
            "unit": "iter/sec",
            "range": "stddev: 0.00015269898564085305",
            "extra": "mean: 18.431577109090952 msec\nrounds: 55"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9896.736205227795,
            "unit": "iter/sec",
            "range": "stddev: 0.00000670429905243283",
            "extra": "mean: 101.0434126224124 usec\nrounds: 10426"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "acf34373d34a7065924422f061da3d3e86b25980",
          "message": "fix: render config_map volumes in kubernetes jobs (merges PR #1560, addresses #1559)\n\njobs.tf.j2 read `volume.config_map.items`, which Jinja resolves to the dict's\nitems() method rather than the `items` key, so any job with a config_map\nvolume failed to render (\"'builtin_function_or_method' object is not\niterable\"), with or without items. pvc.tf.j2 had the same bug with\n`expr.values` in selector.match_expressions. Use key syntax in both, as\ndeployments.tf.j2 does. Output for configs without these keys is unchanged.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-20T23:18:29Z",
          "tree_id": "c1b042d9e879cad406530633707c6606b46fd346",
          "url": "https://github.com/endavis/infrafoundry/commit/acf34373d34a7065924422f061da3d3e86b25980"
        },
        "date": 1795216778786,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 58.475445664785184,
            "unit": "iter/sec",
            "range": "stddev: 0.0004156533262295353",
            "extra": "mean: 17.101195016666892 msec\nrounds: 60"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10665.65628995979,
            "unit": "iter/sec",
            "range": "stddev: 0.0000049423052215229195",
            "extra": "mean: 93.75888110526857 usec\nrounds: 11220"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "d20a9db3cbaae8443260693f4070b6c25f0822d7",
          "message": "fix: keep bracketed text in cli error output (merges PR #1561, addresses #1541)\n\nfix: escape rich markup in cli error and message helpers\n\nRich parsed square brackets in exception messages as markup and dropped\nthem, so an error such as \"actor cannot set scopes: [a b] (403)\" lost the\nbracketed part. Escape message text with rich.markup.escape in\nraise_cli_error and in the semantic console helpers that wrap text in\ntheir own style tags. info() and print() stay raw because callers may\npass markup.\n\nAddresses #1541\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-21T07:55:49Z",
          "tree_id": "9bf0adc09f46db71fe99af3c1596e553a3017ffe",
          "url": "https://github.com/endavis/infrafoundry/commit/d20a9db3cbaae8443260693f4070b6c25f0822d7"
        },
        "date": 1795247813871,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 77.46100642842597,
            "unit": "iter/sec",
            "range": "stddev: 0.0003445380846147865",
            "extra": "mean: 12.909721240505709 msec\nrounds: 79"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13888.357859807875,
            "unit": "iter/sec",
            "range": "stddev: 0.000008690116960718837",
            "extra": "mean: 72.00275296001291 usec\nrounds: 15625"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "68cf90b82d441d3e30f86e03d8a94efd807f55e1",
          "message": "fix: point the oci k3s verify-cluster handler at the blueprint's kubeconfig (merges PR #1562, addresses #1557)\n\nThe verify-cluster after_apply handler defaulted KUBECONFIG to a fixed\n~/.kube/oci-k3s.yaml, so for any other cluster_name it silently skipped\nverification. Pass kubeconfig_local_path through the handler env and expand\na leading ~ in the script, keeping the old default only as a fallback.\n\nThe blueprint default for kubeconfig_local_path references cluster_name, and\nthe package loader rendered it only once, so handler env received the raw\ntemplate. Resolve variable values that reference other variables after all\nsources are merged and before resources and events render; cycles raise\nInvalidConfigurationError.\n\nAddresses #1557\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-21T09:57:54Z",
          "tree_id": "62c1c3f219af2c8e49b041d535dead6cf28f3195",
          "url": "https://github.com/endavis/infrafoundry/commit/68cf90b82d441d3e30f86e03d8a94efd807f55e1"
        },
        "date": 1795255145276,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 49.38051399642605,
            "unit": "iter/sec",
            "range": "stddev: 0.000852439502044039",
            "extra": "mean: 20.250903019607605 msec\nrounds: 51"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7964.450344659183,
            "unit": "iter/sec",
            "range": "stddev: 0.000008987157795095198",
            "extra": "mean: 125.55794269852933 usec\nrounds: 8464"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "91dc3832ce248ae263144b977116d67cd851168f",
          "message": "fix: run the oci k3s verify-cluster checks on the control node when kubectl is missing (merges PR #1564, addresses #1563)\n\nverify-cluster.sh exited 0 without checking anything when kubectl was not on\nthe workstation's PATH, and the handler still reported completed. It now runs\nthe same checks on the control node over ssh as `sudo k3s kubectl`, finding\nthe node the way k3s-dns.sh does (k3s-lib.sh host_fqdn, with the control name\nand tailnet passed through the handler env). Local kubectl stays the first\nchoice. When neither works, the script says verification was skipped and\nrecords a warning in INFRAFOUNDRY_WARNINGS_FILE.\n\nAlso fixes the readiness count: under `set -euo pipefail`, `grep -v \" Ready \"`\nexits 1 when every node is Ready, which made the script fail on a healthy\ncluster. NotReady nodes still produce a warning and exit 0, as before.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-21T10:45:49Z",
          "tree_id": "c82cd3a9d0109cbb893df14ea274abe0ee1803a2",
          "url": "https://github.com/endavis/infrafoundry/commit/91dc3832ce248ae263144b977116d67cd851168f"
        },
        "date": 1795258002393,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 77.36499316482863,
            "unit": "iter/sec",
            "range": "stddev: 0.0003765293109298906",
            "extra": "mean: 12.925742756410093 msec\nrounds: 78"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 14276.231009797824,
            "unit": "iter/sec",
            "range": "stddev: 0.00000433380506856554",
            "extra": "mean: 70.0464989193364 usec\nrounds: 16193"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "04218f08444e0c260f01bce7a31ee9afb57ace5d",
          "message": "feat: resolve secret refs from the owning package's secrets.yaml (merges PR #1566, addresses #1565)\n\nA package's secrets.yaml could be used only as Jinja variables. The\nsecret-backed fields resolved their refs only against the env secrets file:\nkubernetes string_data_secrets and data_secrets, helm value_secret, and any\nresource's terraform_secrets. A service's secret could therefore not live\nwith its package without being rendered into a generated .tf file.\n\nA `package.<key>` ref now resolves from the `variables:` of the secrets.yaml\nin the package that defines the resource, with no fallback to the env file\nor to manifest variables:\n\n- the loader attaches the raw package secrets (excluded from dumps and\n  reprs), the package name and the package path to each package resource;\n- the value travels as TF_VAR_package_<slug(package path)>_<key>, declared\n  sensitive, so two packages using the same key get separate variables and\n  no value reaches a generated file or log line;\n- a shared collector names the variables for the aws, oci, proxmox and\n  kubernetes providers and refuses two sources that map to one name;\n- plan-time validation and apply-time resolution report a missing key, a\n  missing secrets.yaml, an empty key and a package ref outside a package,\n  naming the resource, ref and package but never a value;\n- `package` is a reserved ref prefix, like `outputs`.\n\nUnprefixed and outputs. refs are unchanged. ADR-0031 records the decision.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-21T11:09:40Z",
          "tree_id": "4bb3c3b2d0e3f69821f67a43fa373e63e27ca573",
          "url": "https://github.com/endavis/infrafoundry/commit/04218f08444e0c260f01bce7a31ee9afb57ace5d"
        },
        "date": 1795259463696,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 60.154358687791635,
            "unit": "iter/sec",
            "range": "stddev: 0.0004356046594963979",
            "extra": "mean: 16.623899278689354 msec\nrounds: 61"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 11214.07459347526,
            "unit": "iter/sec",
            "range": "stddev: 0.000005095389326267177",
            "extra": "mean: 89.17365331079881 usec\nrounds: 12429"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "5ae8870d07c2402b1ff3576b07e3cf91023912e0",
          "message": "feat: report where each secret reference resolves in infra doctor for a package or resource (merges PR #1570, addresses #1567)\n\nfeat: report where each secret reference resolves in infra doctor\n\nScoping `infra doctor` with -p/--package or -r/--resource now prints a\n\"Secret sources\" section. Each row names the resource, the field path\n(terraform_secrets[i], string_data_secrets.KEY, data_secrets.KEY,\nset_sensitive[i].value_secret), the reference, where it resolves from\n(the package secrets.yaml, the env secrets.yaml, or the outputs of\nanother provider at apply time) and whether it resolves now.\n\nAn unresolvable reference shows its existing value-free reason and makes\ndoctor exit non-zero. Secret values are never read into the report,\nprinted, logged or included in JSON. Unscoped output is unchanged.\n\nAdd a --format text|json option to infra doctor. In json mode the\nhuman-readable output goes to stderr and stdout carries one JSON\ndocument. Extract output_ref_problem from the terraform_secrets\nvalidator so the report reuses its messages.\n\nAddresses #1567\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-21T11:35:44Z",
          "tree_id": "0a137a23def670359d61c3c614890c6115b00a99",
          "url": "https://github.com/endavis/infrafoundry/commit/5ae8870d07c2402b1ff3576b07e3cf91023912e0"
        },
        "date": 1795261026176,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 65.83224317523747,
            "unit": "iter/sec",
            "range": "stddev: 0.0011494127498740613",
            "extra": "mean: 15.190124956522004 msec\nrounds: 69"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12893.86802000536,
            "unit": "iter/sec",
            "range": "stddev: 0.000004504643831236156",
            "extra": "mean: 77.55624599603931 usec\nrounds: 13549"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "930dc0c9ad07b671644767d5e4dae213a52d7615",
          "message": "fix: resolve references outside the package when infra doctor is scoped to a package (merges PR #1571, addresses #1568)\n\nfix: resolve references outside the package when infra doctor is scoped\n\nA scoped `infra doctor` (-p, -r) handed validators only the selected\nresources, so a name defined elsewhere in the environment, such as an OCI\ncompartment, VCN or subnet, an SDN vnet or an ESXi vswitch, looked undefined\nand doctor exited 1 although the unscoped run passed.\n\nOCI, Proxmox, ESXi, AWS, MikroTik and Tailscale now implement\nvalidate_references_in_context. They report only on the selected resources and\nresolve names against all of the provider's resources in the environment. The\norchestrator already passed that list to providers with the hook. Behaviour\nwithout a scope is unchanged. ValidationContext gains an additive\nreference_resources field for the ESXi sub-validators. OCI and MikroTik drop\nreference entries that duplicate a selected resource.\n\nTest change, approved by the user: test_opnsense_resolves_references_in_context\nused Proxmox as the provider that keeps the plain hook. Proxmox now implements\nthe hook for its SDN vnet lookups, so that assertion pointed at the wrong\nprovider. It now uses OpenWrt, which has no cross-resource name lookups. The\nassertion's intent is unchanged.\n\nAddresses #1568\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-21T11:39:53Z",
          "tree_id": "321b26cbe65ce6c75cb44fffc01c7d1a7e4ab109",
          "url": "https://github.com/endavis/infrafoundry/commit/930dc0c9ad07b671644767d5e4dae213a52d7615"
        },
        "date": 1795261263307,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 103.10032972044927,
            "unit": "iter/sec",
            "range": "stddev: 0.00015745664348194022",
            "extra": "mean: 9.699290028571621 msec\nrounds: 105"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 16454.61426304671,
            "unit": "iter/sec",
            "range": "stddev: 0.0000028748282979387006",
            "extra": "mean: 60.77322652562999 usec\nrounds: 17764"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "ecc573226a86997f4f7864d2c19990cd31c1a873",
          "message": "fix: use the configured oci pass_phrase for an encrypted api signing key (merges PR #1572, addresses #1569)\n\nThe OCI API client loaded the signing key with no password, so an\nencrypted key failed to load and doctor skipped the API checks. The\npass_phrase setting was read nowhere, and the generated Terraform\nprovider block never set private_key_password.\n\nOCIClient now passes pass_phrase to load_pem_private_key. When a\npass_phrase is set, provider.tf.j2 emits private_key_password from a\nsensitive oci_private_key_password variable, fed through a TF_VAR_*\nenvironment variable. Without a pass_phrase the generated files are\nunchanged. The value is never logged, put in an error message or\nwritten to a generated file.\n\nAddresses #1569\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-21T11:45:45Z",
          "tree_id": "59b34dc9d23d72b41d504ddd8ad4067e5cc5a828",
          "url": "https://github.com/endavis/infrafoundry/commit/ecc573226a86997f4f7864d2c19990cd31c1a873"
        },
        "date": 1795261625039,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 70.58022706781124,
            "unit": "iter/sec",
            "range": "stddev: 0.0004474282484095935",
            "extra": "mean: 14.168274055554283 msec\nrounds: 72"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12829.627472174761,
            "unit": "iter/sec",
            "range": "stddev: 0.000004889755530171934",
            "extra": "mean: 77.94458585557739 usec\nrounds: 13645"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "4fcb96e31d7328f7437637de2dfca3e88afbae9c",
          "message": "docs: explain when to use infra doctor, config doctor and infra plan (merges PR #1574, addresses #1573)\n\nAdd a \"Which command when\" section to validation.md comparing foundry\ndoctor, config doctor, infra doctor, infra plan and config show by the\nquestion each answers, its scope and whether it calls the network, with\nthe recommended order. Reword the cli-reference one-liners for infra\nplan, infra doctor and config doctor and link them to the new section.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-21T12:03:58Z",
          "tree_id": "95a19bebba2f2e4361a172d1ada62a91f87e4d50",
          "url": "https://github.com/endavis/infrafoundry/commit/4fcb96e31d7328f7437637de2dfca3e88afbae9c"
        },
        "date": 1795262709254,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 43.658046914840995,
            "unit": "iter/sec",
            "range": "stddev: 0.002488531649132881",
            "extra": "mean: 22.905284836735625 msec\nrounds: 49"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7857.669331165521,
            "unit": "iter/sec",
            "range": "stddev: 0.000012080293010751189",
            "extra": "mean: 127.26419983515277 usec\nrounds: 8487"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "ca150111681301c9702a80829b43058018c085f4",
          "message": "feat: log in to oci k3s nodes as the ansible user, like the proxmox variant (merges PR #1576, addresses #1575)\n\nA new idempotent k3s-bootstrap role connects as the image's ubuntu user\nand creates ansible with the package's ssh_public_key and passwordless\nsudo. It never touches k3s.\n\nThe bootstrap runs in two places:\n- k3s-post-terraform.sh runs it on create, before the main playbook.\n- A new after_apply handler, k3s-bootstrap, runs it first on every\n  apply, so existing clusters get the user before k3s-dns and\n  verify-cluster log in as ansible.\n\nThe OCI scripts and the generated inventory now use ansible. The post-\nterraform script validates ssh_public_key before any connection. No\ninstance or cloud-init change is made, so deployed nodes are not\nreplaced.\n\nThe blueprint README documents the login user of each variant and the\ntailnet ssh rule users. The oci-k3s example doc uses ansible@ for\ntailnet SSH.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-21T12:35:12Z",
          "tree_id": "8c1ebff1f9b2020774e6f4883f99ad483dd05448",
          "url": "https://github.com/endavis/infrafoundry/commit/ca150111681301c9702a80829b43058018c085f4"
        },
        "date": 1795264561958,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 103.27850018586697,
            "unit": "iter/sec",
            "range": "stddev: 0.00020947493070509691",
            "extra": "mean: 9.682557339623758 msec\nrounds: 106"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 16538.49193579704,
            "unit": "iter/sec",
            "range": "stddev: 0.00000504167639677087",
            "extra": "mean: 60.465005145694796 usec\nrounds: 17879"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "599f2abb30f4bc260b2dd8af103d5c7a0f323455",
          "message": "fix: restrict k3s kubeconfig permissions to the owner (merges PR #1579, addresses #1577)\n\nWrite the k3s kubeconfig on the server node with mode 0600 in both\nvariants of the k3s-cluster blueprint, and keep the copy saved on the\ncontroller at 0600 too.\n\n- OCI role: set write-kubeconfig-mode to \"0600\". A localhost file task\n  after the fetch enforces 0600 on kubeconfig_local_path.\n- OCI existing clusters: a new idempotent after_apply step,\n  k3s-kubeconfig-mode, runs after k3s-bootstrap on the control node. It\n  sets write-kubeconfig-mode in config.yaml and chmods k3s.yaml to\n  0600. It restarts nothing.\n- Proxmox script: install with --write-kubeconfig-mode 600 and save\n  the local copy under umask 077, keeping chmod 600. Read the node file\n  through sudo, in remote_kubectl and the Phase 6 read, since it now\n  needs root.\n\nExisting Proxmox clusters are left to a follow-up issue.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-21T12:55:57Z",
          "tree_id": "70848170189a3fa8a6abdf9c2fd191136ea2c2ee",
          "url": "https://github.com/endavis/infrafoundry/commit/599f2abb30f4bc260b2dd8af103d5c7a0f323455"
        },
        "date": 1795265814087,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 48.49212615435424,
            "unit": "iter/sec",
            "range": "stddev: 0.00013134911588165597",
            "extra": "mean: 20.62190461224409 msec\nrounds: 49"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 8011.596434573171,
            "unit": "iter/sec",
            "range": "stddev: 0.000008152502589677544",
            "extra": "mean: 124.81906798058486 usec\nrounds: 8473"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "3245c0e4a03d73278eb1e0af40c9f662fe5154da",
          "message": "fix: restrict the kubeconfig mode on existing proxmox k3s clusters (merges PR #1580, addresses #1578)\n\nExisting Proxmox k3s clusters now get an owner-only node kubeconfig on\nevery apply, as existing OCI clusters already do.\n\n- Move the Proxmox SSH helpers (SSH, SSH_KEEPALIVE, remote_cmd,\n  remote_root_cmd, remote_kubectl) out of k3s-post-terraform.sh into a\n  sourced scripts/proxmox/k3s-lib.sh, unchanged.\n- Add an after_apply handler, k3s-kubeconfig-mode. It runs a node-side\n  script on the server as root, directly or through the jumphost. The\n  script sets write-kubeconfig-mode \"0600\" in config.yaml and rewrites\n  the --write-kubeconfig-mode flag in k3s.service to 600, then runs\n  systemctl daemon-reload, because command-line flags take precedence\n  over config.yaml. It also chmods k3s.yaml to 600. It never restarts\n  k3s. It checks the unit afterwards and fails if a non-600 value is\n  left. Failures are a retried warning (continue_on_error).\n- Pass the handler its server address and jumphost through env.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-21T13:26:39Z",
          "tree_id": "3a730366470609b5eb507cd7e52500fd30682302",
          "url": "https://github.com/endavis/infrafoundry/commit/3245c0e4a03d73278eb1e0af40c9f662fe5154da"
        },
        "date": 1795267675612,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 54.496793934786574,
            "unit": "iter/sec",
            "range": "stddev: 0.0001295732882326828",
            "extra": "mean: 18.349703309090934 msec\nrounds: 55"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10064.700777602751,
            "unit": "iter/sec",
            "range": "stddev: 0.0000061589061401925275",
            "extra": "mean: 99.35715150373142 usec\nrounds: 10607"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "4e69a616fb6bf622e40cc770d87e5fb6bc4eb1dc",
          "message": "feat: give blueprint proxmox vms pre-generated ssh host keys that scripts pin (merges PR #1584, addresses #1581)\n\nAdd `foundry secrets host-keys`, which records an ed25519 host key per VM\nthat sets `ssh_host_key` in its package's SOPS secrets.yaml. A VM not yet\ndeployed gets a generated key pair that cloud-init installs at first boot;\na deployed VM is pinned to the key it presents now, so it is not replaced.\n\nThe Proxmox provider writes the private key into the cloud-config only as a\nsensitive Terraform variable reference, never as a literal. The package\nloader exposes the pinned keys as `ssh_known_hosts`, and the aiqum,\nconsole-connector and k3s-cluster scripts connect with\nStrictHostKeyChecking=yes against them, including the jumphost hop, and\nfail fast on a mismatch.\n\nADR-0032 records the design and where the private key travels.\n\nBREAKING CHANGE: the aiqum, console-connector and Proxmox k3s-cluster\nblueprints now require a recorded host key per VM. Run\n`foundry secrets host-keys --env <env>` before the next plan or apply;\nplan fails with an error naming that command until it has run.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-21T14:16:48Z",
          "tree_id": "c11c1df9a4b133f9cdd370beb724e06180a7c9f0",
          "url": "https://github.com/endavis/infrafoundry/commit/4e69a616fb6bf622e40cc770d87e5fb6bc4eb1dc"
        },
        "date": 1795270672959,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 47.42389905790995,
            "unit": "iter/sec",
            "range": "stddev: 0.00042132970045515787",
            "extra": "mean: 21.08641465306104 msec\nrounds: 49"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7945.737163155166,
            "unit": "iter/sec",
            "range": "stddev: 0.000008098949586054499",
            "extra": "mean: 125.85364698911218 usec\nrounds: 8436"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "389986fa9d0dba1af9c4853364b6139272821b6a",
          "message": "feat: pin pre-generated ssh host keys for the oci k3s nodes (merges PR #1585, addresses #1583)\n\n* feat: pin pre-generated ssh host keys for the oci k3s nodes\n\nExtend pinned SSH host keys to OCI instances with a tailscale block, which\ncovers every k3s-cluster OCI node. A live check showed that Tailscale SSH\npresents the node's /etc/ssh ed25519 key and that ssh-keyscan works\nagainst the tailnet name, so cloud-init ssh_keys is enough.\n\n- The OCI provider adds a text/cloud-config part to the Tailscale module's\n  additional_parts only when a private key exists. A pinned node keeps\n  byte-identical user_data and is not replaced.\n- The OCI validator reports missing or conflicting host keys at plan, and\n  ssh_host_key on an instance without tailscale is an error.\n- `foundry secrets host-keys` now covers OCI instances, pinning deployed\n  nodes by scanning their tailnet name.\n- The OCI k3s scripts connect with StrictHostKeyChecking=yes against the\n  pinned keys, Ansible runs with ANSIBLE_HOST_KEY_CHECKING=True, and the\n  scripts fail fast on a host key mismatch.\n- ADR-0032 records the live-check findings and the OCI exposure.\n\nBREAKING CHANGE: OCI k3s-cluster packages now require a recorded host key\nper node. Run `foundry secrets host-keys --env <env>` before the next plan\nor apply; plan fails with an error naming that command until it has run.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* test: hide only kubectl in the verify-cluster skip test\n\nOn CI kubectl sits in /usr/bin beside bash, so dropping its directory from PATH also dropped bash. Link every other tool in that directory instead.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* test: skip already-linked tools when hiding kubectl\n\nOn CI /bin and /usr/bin are the same directory and hold a dangling link, which exists() reports as missing, so it was linked twice. Use os.path.lexists.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-21T16:00:16Z",
          "tree_id": "ad8026cab0515d5ded4fc24e48a3263bc88cf052",
          "url": "https://github.com/endavis/infrafoundry/commit/389986fa9d0dba1af9c4853364b6139272821b6a"
        },
        "date": 1795276936908,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 78.54638742817026,
            "unit": "iter/sec",
            "range": "stddev: 0.001113161902391341",
            "extra": "mean: 12.731330271738951 msec\nrounds: 92"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 15616.737746198327,
            "unit": "iter/sec",
            "range": "stddev: 0.000004821726786467389",
            "extra": "mean: 64.03386009625703 usec\nrounds: 16833"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "e408ae502653e25ca9129e473f432c860a6d244c",
          "message": "feat: verify the ontap certificate in the aiqum dns pre-check (merges PR #1587, addresses #1586)\n\nThe aiqum initial setup reads ONTAP's DNS configuration with the cluster\nadmin credentials before it adds the cluster. It now does so only to a\ncertificate that matches the new optional ontap_cert_fingerprint package\nvariable (SHA-256).\n\n- Unset: ONTAP is not contacted, and the check reports inconclusive with a\n  hint on how to enable it. Setup carries on as before.\n- Set: the script opens the TLS connection, compares the peer\n  certificate's SHA-256, and sends the request with credentials only on a\n  match. A mismatch raises before any request is written and names both\n  fingerprints.\n- Fingerprints are accepted with or without colons, in either case, and\n  with openssl's \"sha256 Fingerprint=\" prefix.\n\nThe AIQUM connections keep their existing first-boot TLS handling.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-21T17:15:09Z",
          "tree_id": "c053e2ad584cad17779e0e8bfd572dcd46c42817",
          "url": "https://github.com/endavis/infrafoundry/commit/e408ae502653e25ca9129e473f432c860a6d244c"
        },
        "date": 1795281373393,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 72.04415330588544,
            "unit": "iter/sec",
            "range": "stddev: 0.0005747497574311949",
            "extra": "mean: 13.880376881579755 msec\nrounds: 76"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 14439.924307295787,
            "unit": "iter/sec",
            "range": "stddev: 0.000004180101442200874",
            "extra": "mean: 69.25244057510392 usec\nrounds: 16138"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "11968ae9c60a7f79b0a813ea7ec879923d009b93",
          "message": "feat: check ssh host keys for package connections to jumphosts, esxi and proxmox hosts (merges PR #1589, addresses #1588)\n\n* feat: check ssh host keys for package connections to jumphosts, esxi and proxmox hosts\n\nEvery SSH and Ansible connection the package makes now verifies the host\nkey.\n\n- Long-lived hosts (jumphosts, ESXi hosts, Proxmox nodes) are checked with\n  StrictHostKeyChecking=yes against the operator's normal known_hosts.\n  The option is defined once in core/ssh_options.py and reaches templates\n  through a Jinja global. UserKnownHostsFile=/dev/null is gone.\n- An unknown or changed key fails with a hint that names the host and how\n  to record its key: connect once with ssh, or ssh-keyscan after checking\n  the fingerprint. The hint is added to the script handler's mkdir and\n  rsync errors, the preflight's jumphost failure, the ESXi exporter and\n  the Terraform error summary.\n- The infra doctor preflight probes a deployed blueprint VM only against\n  the package's pinned keys, staged in a mode-0600 temporary file with\n  HostKeyAlias. Without pinned keys, the probe is skipped with a hint to\n  run `foundry secrets host-keys`.\n- The generated ansible.cfg for the host and oci providers sets\n  host_key_checking = True.\n- ADR-0033 records the trust model, and a new guide covers migration.\n\nBREAKING CHANGE: a jumphost, ESXi host, Proxmox node or Ansible target\nwhose host key is not in the operator's known_hosts now fails until its\nkey is recorded. See docs/guides/ssh-host-key-checking.md.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* test: check hosts in host-key hint tests with a word-bounded regex\n\nCodeQL read the hostname substring asserts as incomplete URL sanitization. The tests only check that the message names the host, so use a word-bounded regex with the same meaning.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-21T17:59:04Z",
          "tree_id": "236833c99e33018b3529443d7b90247dbf8d4556",
          "url": "https://github.com/endavis/infrafoundry/commit/11968ae9c60a7f79b0a813ea7ec879923d009b93"
        },
        "date": 1795284017635,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 103.06500695450146,
            "unit": "iter/sec",
            "range": "stddev: 0.00008358220908215124",
            "extra": "mean: 9.70261420000151 msec\nrounds: 105"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 16486.51066754692,
            "unit": "iter/sec",
            "range": "stddev: 0.00000471928753775915",
            "extra": "mean: 60.65564874006133 usec\nrounds: 17739"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "74c81406ddd6d156df9f2e2ff9ba5d3f461347d6",
          "message": "feat: pass the vaultwarden master password to bw by environment variable (merges PR #1591, addresses #1590)\n\nVaultwardenProvider now unlocks with `bw unlock --passwordenv BW_PASSWORD\n--raw`. bw reads the password from the environment it inherits, so the\nvalue never appears on the command line. The not-found error in _run_bw\nnames only the bw subcommand instead of the full argument list.\n\nTests run the provider against a stub bw that records its arguments and\nenvironment. The docs say how the password reaches bw.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-21T18:14:19Z",
          "tree_id": "d10a46ed4c1442e01365b05c323a40e6ded5f824",
          "url": "https://github.com/endavis/infrafoundry/commit/74c81406ddd6d156df9f2e2ff9ba5d3f461347d6"
        },
        "date": 1795284936663,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 59.743978416223506,
            "unit": "iter/sec",
            "range": "stddev: 0.0005413596745868596",
            "extra": "mean: 16.738088532256995 msec\nrounds: 62"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 11179.176218160545,
            "unit": "iter/sec",
            "range": "stddev: 0.000006023656786034548",
            "extra": "mean: 89.4520294237336 usec\nrounds: 12201"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "b2edd8332eb55cca3a3be5dd0a7147598b4a5e29",
          "message": "docs: move contributor material out of the readme and make it an entry point to the docs (merges PR #1592, addresses #1582)\n\nREADME.md is now the user entry point:\n- what InfraFoundry is;\n- an accurate provider and secrets-backend list;\n- a quick start matching the two setup scripts;\n- the core concepts;\n- the everyday doctor, plan and apply command flow;\n- a map of the docs sections.\n\nThe contributor sections moved to docs/development/. Setup, environment\nvariables, manual setup and tooling go to the new contributor-setup.md.\nThe gh requirement goes to AI_SETUP.md. Tasks, tests, pre-commit and\nreleases were already covered by doit-tasks-reference.md, ci-cd-testing.md\nand release-and-automation.md, which are now linked instead of duplicated.\n\nThe README.md entry in pyproject-template-divergences.md records the new\ndivergence, so a template sync does not restore the dev sections.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-21T18:24:28Z",
          "tree_id": "02a511e9d5ada7aa4c0d3a58d15ba15a8f7fc6e6",
          "url": "https://github.com/endavis/infrafoundry/commit/b2edd8332eb55cca3a3be5dd0a7147598b4a5e29"
        },
        "date": 1795285561244,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 70.1637432419973,
            "unit": "iter/sec",
            "range": "stddev: 0.00047807337396109546",
            "extra": "mean: 14.252375283783872 msec\nrounds: 74"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13148.30070056654,
            "unit": "iter/sec",
            "range": "stddev: 0.000006665137274943427",
            "extra": "mean: 76.05545558879038 usec\nrounds: 15334"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "6d0456fdce90ef173d2f2a0175188a8fe2cdbc7d",
          "message": "feat: add a bitwarden secret:// backend for vaultwarden items (merges PR #1593, addresses #1520)\n\n* feat: add a bitwarden secret:// backend for vaultwarden items\n\nAdd secret://bitwarden/<item>/<field>, resolved through the bw CLI against\na Vaultwarden or Bitwarden server configured per environment under\nsecret_backends.bitwarden (https server, optional organization and\ncollection scope). Each process gets a private 0700 bw app-data directory;\nthe session logs in with an API key, unlocks with --passwordenv, syncs, and\nis locked, logged out and removed at exit. Credentials come from env or\nenv_secrets URIs and travel only in the subprocess environment, never in\nargv, logs or error messages.\n\nEvery secret:// call site now goes through one resolver built from the\nenvironment's configured backends, and the Terraform and Ansible bridges\n(tf var naming, the terraform_secrets validator, tailscale auth keys)\naccept bitwarden URIs alongside env_secrets.\n\nADR-0034 records the design; ADR-0029 and ADR-0031 note the amendment.\n\nBREAKING CHANGE: VaultwardenProvider (infrafoundry.core.secrets.providers.vaultwarden)\nis removed. Configure secret_backends.bitwarden in the environment and\nreference values as secret://bitwarden/<item>/<field>; the migration steps\nare in docs/configuration/secrets-vaultwarden.md.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* fix: drop the loaded-backend debug line from the secret resolver\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* docs: record the vaultwarden live test in the bitwarden backend page\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* fix: apply the bitwarden collection scope to listed items\n\nbw list items ignores --collectionid when --organizationid is also given,\nso a name lookup scoped to one collection matched same-named items in\nsibling collections of the organization. Re-apply both scope filters to\nevery listed item, and make the test stub behave like the real bw.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-21T21:02:44Z",
          "tree_id": "dc0e238a86f4b7ab03ed21f95c9464a20b2504ad",
          "url": "https://github.com/endavis/infrafoundry/commit/6d0456fdce90ef173d2f2a0175188a8fe2cdbc7d"
        },
        "date": 1795295029295,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 45.83943956449028,
            "unit": "iter/sec",
            "range": "stddev: 0.0003188241595025819",
            "extra": "mean: 21.81527543750021 msec\nrounds: 48"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7741.181505761922,
            "unit": "iter/sec",
            "range": "stddev: 0.000011966239282580997",
            "extra": "mean: 129.1792472835935 usec\nrounds: 8375"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "abf2902d4cd845e04ab8826a69176a1c85ce717f",
          "message": "feat: resolve secret:// uris in every provider's settings (merges PR #1595, addresses #1594)\n\nProvider settings resolved secret:// values only where a call site opted\nin (MikroTik and OpenWrt load_settings, the Tailscale terraform env vars).\nEverywhere else a URI reached Terraform or the API client as a literal.\n\nAdd shared helpers in infrafoundry.secrets.environment:\nresolve_secret_settings, resolved_provider_settings,\nwith_resolved_provider_settings, resolved_environment_data and the\noffline provider_settings_secret_problems. Route every reader that\nconnects through them: terraform env vars (now resolved by default, mapped\nkeys only), the OPNsense API client per firewall and interface-assignment\nSSH target, the live validator hooks behind infra doctor for OPNsense,\nProxmox, OCI, Kubernetes and ESXi, the Proxmox SDN dry run, and\nprovider proxmox export / dump. ESXi hostname and username given as URIs\nbecome TF_VAR_* env vars instead of terraform.tfvars entries. Offline\npaths (infra plan, presence-only validators such as Tailscale) check a\nURI's shape and backend without contacting a vault, so bw still starts\nonly when a bitwarden value is actually needed.\n\nADR-0020 and ADR-0034 carry amendment notes.\n\nBREAKING CHANGE: TerraformGeneratorMixin.build_terraform_env_vars no longer\naccepts resolve_secret_uris; settings secret:// URIs are always resolved.\nDrop the keyword from third-party provider calls.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-21T21:36:05Z",
          "tree_id": "8f87deec0358fae1f54cfe027bb49b7738585b0d",
          "url": "https://github.com/endavis/infrafoundry/commit/abf2902d4cd845e04ab8826a69176a1c85ce717f"
        },
        "date": 1795297034053,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 47.89517365344157,
            "unit": "iter/sec",
            "range": "stddev: 0.00032837305572478294",
            "extra": "mean: 20.878930458333222 msec\nrounds: 48"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7814.576821921662,
            "unit": "iter/sec",
            "range": "stddev: 0.00000921628814760046",
            "extra": "mean: 127.9659823926451 usec\nrounds: 8292"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "43ece7e94a1f75fa1f66a4b6a79d3e1a34cbbd35",
          "message": "fix: report each unresolvable settings secret once, against its own instance (merges PR #1597, addresses #1596)\n\nA provider-settings secret:// URI that failed to resolve was reported once\nper live validator hook, without the instance label, and from whichever\nfirewall's entry failed first, because the whole settings block was\nresolved for every instance.\n\n- resolved_provider_settings resolves only the shared keys and the\n  addressed instance's entry (OPNsense firewalls:, Kubernetes clusters:);\n  sibling entries stay unresolved copies, so they make no vault calls.\n- resolved_env_or_report labels the error with the instance name and adds\n  it once per report, which fixes the duplication for OPNsense, Proxmox,\n  OCI and Kubernetes.\n- The OPNsense HA pair check resolves the ha_backup firewall's own\n  settings; a failure there is the existing CARP-read warning.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-21T21:58:16Z",
          "tree_id": "ff91d3383bdf13814294227815c73f2afd7f6496",
          "url": "https://github.com/endavis/infrafoundry/commit/43ece7e94a1f75fa1f66a4b6a79d3e1a34cbbd35"
        },
        "date": 1795298376065,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 101.98708974570692,
            "unit": "iter/sec",
            "range": "stddev: 0.00033456068770289834",
            "extra": "mean: 9.805162619047028 msec\nrounds: 105"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 16284.062184368706,
            "unit": "iter/sec",
            "range": "stddev: 0.000003310507283024108",
            "extra": "mean: 61.40973847176251 usec\nrounds: 18021"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "ee25ccebbffa38e57116adcfda172b903994c10b",
          "message": "fix: accept interface net keywords for every assigned opnsense interface (merges PR #1599, addresses #1598)\n\nThe firewall-rule and NAT-rule validators checked source_net,\ndestination_net and target against a static keyword set naming only the\nlan/wan forms, so <iface> and <iface>ip for optional interfaces warned\nalthough OPNsense accepts them.\n\nBoth validators now share one accepted set: the static fallback, <id> and\n<id>ip for every managed interface assignment and every live interface\nidentifier, and the networks the box itself offers through\nfirewall/filter/listNetworkSelectOptions. infra doctor reads that endpoint\nread-only, only when rules are in scope; a failed read falls back to the\nderived set. An unknown interface such as opt99 still warns, and offline\nvalidation makes no API call.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-21T23:15:50Z",
          "tree_id": "2f48a3450bdbfbc90b95a292d11f348138138e92",
          "url": "https://github.com/endavis/infrafoundry/commit/ee25ccebbffa38e57116adcfda172b903994c10b"
        },
        "date": 1795303024724,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 98.28196747123731,
            "unit": "iter/sec",
            "range": "stddev: 0.001156901679609574",
            "extra": "mean: 10.174806485153594 msec\nrounds: 101"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 16349.781882060666,
            "unit": "iter/sec",
            "range": "stddev: 0.0000035804388273127012",
            "extra": "mean: 61.16289545716947 usec\nrounds: 17457"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "feaf67148bdc1fd227b4f6938998a6ec2f14d7be",
          "message": "feat: prune one provider's rows with state prune --provider (merges PR #1602, addresses #1600)\n\nAdd a repeatable --provider/-P option to `foundry state prune`. It deletes\nonly the named providers' resources, the dependencies touching them and the\ndeployment events stamped with them, leaving deployments, locks, other\nproviders and other environments untouched. Instance ids such as\nopnsense@fw-b match only themselves.\n\nA provider still configured in the environment (providers, provider_settings\nor YAML resources) is refused unless --force is given. Dry run, backup,\nconfirmation and the lock guard behave as for an environment prune.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-22T11:11:17Z",
          "tree_id": "47191fa3d2984e0b774401d97757d238cdae8452",
          "url": "https://github.com/endavis/infrafoundry/commit/feaf67148bdc1fd227b4f6938998a6ec2f14d7be"
        },
        "date": 1795345957487,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 64.8577717384778,
            "unit": "iter/sec",
            "range": "stddev: 0.0013508530184167696",
            "extra": "mean: 15.418352700000883 msec\nrounds: 70"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12893.078607968922,
            "unit": "iter/sec",
            "range": "stddev: 0.000004565285604965454",
            "extra": "mean: 77.5609945775032 usec\nrounds: 13647"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "882034d18964760ef7f62d27bfea94031ca83155",
          "message": "fix: skip dispatch for providers the environment does not configure (merges PR #1603, addresses #1601)\n\nA provider with managed state rows but no configuration in the\nenvironment (not in providers, no provider_settings block) was dispatched\nwith an empty resource list and failed on its missing settings. It is now\nnot dispatched; a WARNING names the provider and its row count and\nsuggests `foundry state prune --env <env> --provider <name>`.\n\nThe provider filter is applied before the managed-only dispatch is\nannounced, so a provider excluded by -P prints nothing.\n\nAddresses #1601\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-22T11:21:03Z",
          "tree_id": "5f9f5d094e883366abeafe4c1d3170a0aac7c602",
          "url": "https://github.com/endavis/infrafoundry/commit/882034d18964760ef7f62d27bfea94031ca83155"
        },
        "date": 1795346539548,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 80.87199704682898,
            "unit": "iter/sec",
            "range": "stddev: 0.0006258977899649078",
            "extra": "mean: 12.365219563218519 msec\nrounds: 87"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13960.160058440404,
            "unit": "iter/sec",
            "range": "stddev: 0.000004719927093364314",
            "extra": "mean: 71.632416520568 usec\nrounds: 14830"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "33987c40362e25e4ffef1aca2affaed5e33afea2",
          "message": "fix: reuse one bw device identity across runs of the bitwarden backend (merges PR #1605, addresses #1604)\n\nEvery run used a fresh BITWARDENCLI_APPDATA_DIR, so bw generated a new\ndevice id each time, and the server emailed a new-device notice per run.\n\nThe backend now persists only bw's app id (global_applicationId_appId) in a\n0600 file under $INFRAFOUNDRY_STATE_HOME/bw/<server-hash>/ (default\n~/.infrafoundry), and seeds it into each fresh data.json before login. The\nper-run directory, lock, logout and removal are unchanged. bw logout keeps\nthe API client secret in data.json, so the directory itself is still never\nreused.\n\n- The file is created with O_EXCL: when two runs race, the stored id wins.\n- A symlinked, group- or world-writable or foreign-owned file is ignored,\n  and so is a non-UUID id; any I/O error falls back to bw's own id.\n- New optional setting secret_backends.bitwarden.device_id_file (absolute\n  path; ~ expands).\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-22T11:44:37Z",
          "tree_id": "e82c70a3d38b35c40c7586ba763613ca48ee372c",
          "url": "https://github.com/endavis/infrafoundry/commit/33987c40362e25e4ffef1aca2affaed5e33afea2"
        },
        "date": 1795347928834,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 73.6199871414611,
            "unit": "iter/sec",
            "range": "stddev: 0.0006253031363178497",
            "extra": "mean: 13.58326778947266 msec\nrounds: 76"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 14485.378061999027,
            "unit": "iter/sec",
            "range": "stddev: 0.000004375474075414881",
            "extra": "mean: 69.03513292645101 usec\nrounds: 15911"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "2e70cc4be3a36397b6000cba4068d6ba6c0e5a47",
          "message": "fix: cache bitwarden item lookups so provider settings do not re-run bw per component (merges PR #1607, addresses #1606)\n\nEvery OPNsense component builds its API client through\nclient_from_environment, which resolves the provider settings again. A new\nBitwardenSecretBackend ran `bw list items` for every lookup, so a plan made\n108 item lookups and 216 bw runs, and spent about 96% of its time in bw.\n\n_BitwardenSession now keeps an in-memory item cache, shared per process\nand scope like the session itself. The cache lookup and the store run\nunder the session lock.\n\n- Cached: found items, and not-found results (with the same message).\n- Not cached: ambiguous names, bw failures and totp, which still runs\n  every time.\n- teardown() clears the cache. Values never reach disk or logs.\n\nA prod-sized OPNsense plan drops from about 4.5 minutes to about 30 s.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-22T18:46:26Z",
          "tree_id": "7d8efd6bd8e6d113286235eaffa4e45df72a487a",
          "url": "https://github.com/endavis/infrafoundry/commit/2e70cc4be3a36397b6000cba4068d6ba6c0e5a47"
        },
        "date": 1795373259697,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 68.80022295148412,
            "unit": "iter/sec",
            "range": "stddev: 0.000701215003220061",
            "extra": "mean: 14.534836619718085 msec\nrounds: 71"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12954.344655626795,
            "unit": "iter/sec",
            "range": "stddev: 0.000004870349679550763",
            "extra": "mean: 77.19417898655676 usec\nrounds: 13677"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "a528043e5a1b945de9431b845d80861b2d58fb93",
          "message": "fix: accept the loader-injected name key on trust.cas and trust.certs (merges PR #1610, addresses #1608)\n\nEvery config loader copies the entry name into its config, but the trust CA\nand certificate key sets did not allow it, so any trust.cas or trust.certs\nresource failed validation with \"unknown key 'name'\", and an OpenVPN\ninstance could not reference a CA declared in YAML.\n\nname is now accepted in the trust validator's and the trust service's key\nsets, as openvpn.static_keys and openvpn.instances already do. The parsers\nread only named keys, so name never reaches the wire body, and identity\nstays description.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-22T21:13:59Z",
          "tree_id": "3f1d8ea6121073844e418916384ea6811f5d7858",
          "url": "https://github.com/endavis/infrafoundry/commit/a528043e5a1b945de9431b845d80861b2d58fb93"
        },
        "date": 1795382118560,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 67.84548997020933,
            "unit": "iter/sec",
            "range": "stddev: 0.00042548008250838933",
            "extra": "mean: 14.73937324999931 msec\nrounds: 72"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12919.429678632567,
            "unit": "iter/sec",
            "range": "stddev: 0.00000529911573260733",
            "extra": "mean: 77.402797559547 usec\nrounds: 13604"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "7b26b04dd5445a6ff073c75cef7adbd372a56d75",
          "message": "feat: support advertise_exit_node in the tailscale block for vms and instances (merges PR #1612, addresses #1611)\n\nThe tailscale: block shared by the AWS, OCI and Proxmox providers had no way\nto make a node an exit node, although the pinned tailscale cloud-init module\n(v0.0.11) has an advertise_exit_node variable and enables IP forwarding for\nit.\n\nThe block now takes an optional boolean advertise_exit_node (default\nfalse), validated and carried in tailscale_module_config.\n\n- Templates: the three cloud-init templates render advertise_exit_node =\n  true only when it is set, so generated Terraform for existing configs is\n  unchanged.\n- host provider: it enrolls with tailscale up rather than the module, so\n  advertise_exit_node: true there is an error instead of being silently\n  dropped.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-22T21:58:34Z",
          "tree_id": "477c2d8699b0e60164d53d90403e869c24d7a001",
          "url": "https://github.com/endavis/infrafoundry/commit/7b26b04dd5445a6ff073c75cef7adbd372a56d75"
        },
        "date": 1795384785599,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 59.963536743454384,
            "unit": "iter/sec",
            "range": "stddev: 0.0005304825573944332",
            "extra": "mean: 16.676801508195894 msec\nrounds: 61"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10996.469030075097,
            "unit": "iter/sec",
            "range": "stddev: 0.000008006654763858283",
            "extra": "mean: 90.93828184893007 usec\nrounds: 12159"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "3b3df6490f60f9f0a26403ddbc90bf2f1018196b",
          "message": "feat: adopt existing proxmox vms and templates with an import_id field (merges PR #1614, addresses #1613)\n\nA Proxmox VM or template that exists on the cluster but is missing from\nthe Terraform state could not be adopted through InfraFoundry: the plan\nshowed it as new, and an apply would try to create a second VM with the\nsame VMID.\n\nThe framework-wide import_id field already rendered an import block for\nregular VMs, but:\n- templates got none, because the shared name match does not reach their\n  template_ prefix. templates.tf.j2 now renders the block itself, for\n  both the download-image and the clone forms;\n- the value was never checked. A new validator requires <node>/<vmid>\n  with a valid VMID, and that the parts match the configured target_node\n  and vmid, since a mismatched id would adopt a different VM into the\n  address;\n- on OVA and disk-image VMs, which render no importable VM resource, the\n  field was dropped silently. It is now an error.\n\nDocs gain an \"Adopting existing VMs and templates\" section, and the\nimport_id examples elsewhere now use the <node>/<vmid> form and the bpg\nresource type.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-22T23:11:47Z",
          "tree_id": "323af198e3848165aeaecd47db3b6d10dfa241ab",
          "url": "https://github.com/endavis/infrafoundry/commit/3b3df6490f60f9f0a26403ddbc90bf2f1018196b"
        },
        "date": 1795389153805,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 75.25894839019065,
            "unit": "iter/sec",
            "range": "stddev: 0.0005453057036631698",
            "extra": "mean: 13.287456460530896 msec\nrounds: 76"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 14350.15945818816,
            "unit": "iter/sec",
            "range": "stddev: 0.000004806831829378898",
            "extra": "mean: 69.68563679823104 usec\nrounds: 15914"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "e39a78f789e1fa5f3347379d4600928bc830e04a",
          "message": "feat: pass import_id through the service-vm blueprint (merges PR #1616, addresses #1615)\n\nA package built from service-vm could not use the Proxmox import_id\nfield: the blueprint renders only the variables it declares, so an\nimport_id set in the package was dropped silently, and a VM lost from\nthe Terraform state stayed \"will be created\" on every plan.\n\nThe blueprint now declares an optional import_id variable (default\nempty) and renders it on the VM entry only when set. Output is\nunchanged without it, and the provider's <node>/<vmid> validation\napplies when it is set. The README documents the variable and links to\nthe adopt workflow.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-22T23:26:24Z",
          "tree_id": "60a7a20dd9bab5a4127ade36a8d0989287fe60c7",
          "url": "https://github.com/endavis/infrafoundry/commit/e39a78f789e1fa5f3347379d4600928bc830e04a"
        },
        "date": 1795390069744,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 67.43854360427854,
            "unit": "iter/sec",
            "range": "stddev: 0.0006513711662627686",
            "extra": "mean: 14.828315478873366 msec\nrounds: 71"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12926.901136674182,
            "unit": "iter/sec",
            "range": "stddev: 0.000005872292407724776",
            "extra": "mean: 77.35806048388167 usec\nrounds: 13640"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "063ebfa66929794eab326ecec62b679b020a3907",
          "message": "feat: order proxmox clones after a template defined in the same environment (merges PR #1618, addresses #1617)\n\nThe generated VM resource named its clone source by a literal VMID, so\nTerraform saw no link between a new template and a VM cloning it. The\ntwo were created in parallel, and the clone failed because its source\ndid not exist yet.\n\ngenerate_terraform now maps each VM whose clone.vm_id equals the vmid of\na template in the same config to that template's resource address, and\nvms.tf.j2 renders it in depends_on, merged with the SDN applier\ndependency when both apply. The literal vm_id is kept, and a VM cloning\nanything else renders exactly as before.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-22T23:45:17Z",
          "tree_id": "c1722a749fa9722b875581ee62b9058ce0547fed",
          "url": "https://github.com/endavis/infrafoundry/commit/063ebfa66929794eab326ecec62b679b020a3907"
        },
        "date": 1795391193518,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 48.30800845471285,
            "unit": "iter/sec",
            "range": "stddev: 0.0002463330469682943",
            "extra": "mean: 20.70050146938818 msec\nrounds: 49"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7992.568270719336,
            "unit": "iter/sec",
            "range": "stddev: 0.000008743472853880238",
            "extra": "mean: 125.11622874257907 usec\nrounds: 8503"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "b825bc20fea766075aaa7c942dda23d51fad2b38",
          "message": "feat: install packages into proxmox download-image templates at build time (merges PR #1624, addresses #1622)\n\nA template built from download_image was the distribution's cloud image\nunchanged. Clones had to install packages such as qemu-guest-agent\nthrough cloud-init on first boot, which fails when the clone's network\nis not ready. Proxmox then cannot see the VM, and every Terraform\noperation waits out the agent timeout.\n\nTemplates now take an optional customize block, packages only:\n- A terraform_data step copies the downloaded image on the node to\n  <name>-customized.<ext>, runs virt-customize --install on the copy\n  over the existing SSH path, and the template disk imports from that\n  copy. The download is never modified, so its drift detection stays\n  quiet.\n- A change to customize replaces the template.\n- Destroying the step removes the copy.\n- A node without virt-customize fails with a message naming\n  libguestfs-tools.\n- The validator rejects customize without download_image, unknown keys,\n  empty or malformed package lists, and archive (.ova/.ovf) downloads.\n- Templates without customize render unchanged.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-23T10:47:05Z",
          "tree_id": "b8abffd647da5d02fbb1e12b17d084324185ebf7",
          "url": "https://github.com/endavis/infrafoundry/commit/b825bc20fea766075aaa7c942dda23d51fad2b38"
        },
        "date": 1795430884920,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 96.36524617081389,
            "unit": "iter/sec",
            "range": "stddev: 0.0000856929190117651",
            "extra": "mean: 10.377185134020543 msec\nrounds: 97"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 15741.78661046158,
            "unit": "iter/sec",
            "range": "stddev: 0.0000034396522846509393",
            "extra": "mean: 63.525190929435304 usec\nrounds: 16493"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "0da4fe8c68515338f93b4b882785199735c438c2",
          "message": "fix: replace a proxmox template when customize is added to it (merges PR #1626, addresses #1625)\n\nThe template VM's replace_triggered_by referenced the customize step\nitself. Terraform fires replace_triggered_by only on an update or a\nreplacement of the referenced resource, never on its first create.\nAdding customize to an existing template therefore created the step and\nupdated the template in place, keeping the stock image while the apply\nreported success.\n\nEvery download_image template now renders a template_build_<name>\nidentity resource, and replace_triggered_by references it. Its triggers\nhold the download id and the customize package list (empty when unset),\nso adding, changing or removing customize replaces it and with it the\ntemplate. On upgrade, the identity resource is a first-time create and\nreplaces nothing; the docs say to apply once before adding customize.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-23T11:49:08Z",
          "tree_id": "d0c69db8c8dd3a386248ab703e61a5189b1efdb0",
          "url": "https://github.com/endavis/infrafoundry/commit/0da4fe8c68515338f93b4b882785199735c438c2"
        },
        "date": 1795434633090,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 57.365748395428156,
            "unit": "iter/sec",
            "range": "stddev: 0.0003416384347241389",
            "extra": "mean: 17.432004775861973 msec\nrounds: 58"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10938.987681530663,
            "unit": "iter/sec",
            "range": "stddev: 0.0000053374613344000035",
            "extra": "mean: 91.41613731665457 usec\nrounds: 12067"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "e4559bcd532b3e38b06b7bf500d57d307adbdec7",
          "message": "feat: optional ssh settings in the opnsense-vm blueprint bootstrap (merges PR #1628, addresses #1627)\n\nOPNsense 26.1 has no API for its SSH settings, so a firewall built from\nthe blueprint always came up with SSH off. The first-boot bootstrap now\ntakes ssh_enabled, ssh_root_login, ssh_password_auth and\nssh_authorized_keys and writes them into config.xml. With the defaults\nthe rendered bootstrap PHP is unchanged. The role refuses SSH on with\nneither password auth nor a key.\n\nAddresses #1627\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-23T14:42:23Z",
          "tree_id": "e89aa4299a692fd1a1533e5509ce44c9cc260b96",
          "url": "https://github.com/endavis/infrafoundry/commit/e4559bcd532b3e38b06b7bf500d57d307adbdec7"
        },
        "date": 1795445014984,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 51.44057512158283,
            "unit": "iter/sec",
            "range": "stddev: 0.0022463955809060338",
            "extra": "mean: 19.439907070176435 msec\nrounds: 57"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10705.701609766918,
            "unit": "iter/sec",
            "range": "stddev: 0.000005605461849292577",
            "extra": "mean: 93.40817037976194 usec\nrounds: 11222"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "1e176160c0489aee9710b866cf02d96f837c1669",
          "message": "fix: stop a rebuild whose host key pin has no private key (merges PR #1631, addresses #1630)\n\nA VM pinned while deployed records only its public key, so cloud-init\ninstalls no key on a rebuilt VM and its post-Terraform script fails after\nthe VM is created. The suggested --regenerate is then refused because\nthe failed apply deployed the VM.\n\nPlan and apply now stop before creating an undeployed VM with a\npublic-only pin and name the --regenerate command. The blueprint\nscripts' mismatch message gives the order that works (destroy,\nregenerate, apply), and the docs and --regenerate help say the same.\n\nAddresses #1630\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-23T15:22:20Z",
          "tree_id": "6690cb10c5b69ecc7dda3550eaafc4be9a7848a2",
          "url": "https://github.com/endavis/infrafoundry/commit/1e176160c0489aee9710b866cf02d96f837c1669"
        },
        "date": 1795447454854,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 70.64320041359896,
            "unit": "iter/sec",
            "range": "stddev: 0.0003438675276433666",
            "extra": "mean: 14.155644055552981 msec\nrounds: 72"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12907.270660390324,
            "unit": "iter/sec",
            "range": "stddev: 0.000004832793979583627",
            "extra": "mean: 77.47571320936096 usec\nrounds: 13672"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "0510827040dcc470f6063093a8a5b12fda8821e1",
          "message": "fix: give a ballooned console-connector vm its full memory for the install (merges PR #1633, addresses #1632)\n\nThe virtio balloon lowers the guest's MemTotal, so with balloon set the\nagent installer's memory check could fail when the host had reclaimed\nmemory. When balloon is set, the post-Terraform script now raises the\nVM's balloon minimum to memory on the Proxmox node (root SSH to the new\noptional pve_host input, or target_node), waits for MemTotal to reach the\ninstaller minimum, and restores the configured balloon after the install,\nalso on failure or a timeout kill. Corrects the README sizing note.\n\nAddresses #1632\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-23T15:32:52Z",
          "tree_id": "0b09597833ae4a798fc2ba3b160a4da2d3c3265a",
          "url": "https://github.com/endavis/infrafoundry/commit/0510827040dcc470f6063093a8a5b12fda8821e1"
        },
        "date": 1795448054088,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 63.069738346178816,
            "unit": "iter/sec",
            "range": "stddev: 0.0010814057877391785",
            "extra": "mean: 15.85546454166615 msec\nrounds: 72"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12783.956615659115,
            "unit": "iter/sec",
            "range": "stddev: 0.000005261118491630337",
            "extra": "mean: 78.22304393423053 usec\nrounds: 13543"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "095e22dbdfef1862cd1d9f40ae922c42eec7e1db",
          "message": "fix: set the balloon target directly before the console-connector install (merges PR #1635, addresses #1634)\n\nRaising the balloon minimum alone left the live target where the host\nhad put it, and autoballooning grows it only about 100 MiB per 10 s, so\na VM that started well below memory timed out in the 300 s wait. The\nscript now also sets the live target to memory through the QEMU monitor\n(warning and relying on autoballooning if that call fails), and the wait\nlimit is 600 s.\n\nAddresses #1634\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-23T16:27:25Z",
          "tree_id": "de561bb478fd6479328ca0f2bbcc952cf3704316",
          "url": "https://github.com/endavis/infrafoundry/commit/095e22dbdfef1862cd1d9f40ae922c42eec7e1db"
        },
        "date": 1795451329806,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 45.34395906766436,
            "unit": "iter/sec",
            "range": "stddev: 0.0004976273803826926",
            "extra": "mean: 22.053654346938558 msec\nrounds: 49"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7968.377529444724,
            "unit": "iter/sec",
            "range": "stddev: 0.000009684911254269336",
            "extra": "mean: 125.49606194043933 usec\nrounds: 8492"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "81aea7b63beb3ca7ccc3cd4e5b1a2a1dda9d1c04",
          "message": "fix: run the console agent's register step before setup (merges PR #1637, addresses #1636)\n\nA fresh 4.12 agent refuses setup-portal/init with HTTP 412 until its own\nsetup-portal/register step has run, which the agent's web UI does on boot\nwhen no Console login (auth0 clientId) is configured. The registration\nscript now does the same: when support-services shows no clientId it\nPOSTs setup-portal/register to the pinned agent, treats 409 as done,\nwaits for the clientId, then runs init as before.\n\nAddresses #1636\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-23T17:30:30Z",
          "tree_id": "5b9dda64af94c60886799c56eb7ee5efcb82be2a",
          "url": "https://github.com/endavis/infrafoundry/commit/81aea7b63beb3ca7ccc3cd4e5b1a2a1dda9d1c04"
        },
        "date": 1795455119227,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 68.20655348774325,
            "unit": "iter/sec",
            "range": "stddev: 0.000364282735488127",
            "extra": "mean: 14.661347757143313 msec\nrounds: 70"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13004.093862991242,
            "unit": "iter/sec",
            "range": "stddev: 0.000004531266795734077",
            "extra": "mean: 76.89886050776144 usec\nrounds: 13671"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "4d931d351bdcb110dcc6c6a3a480b978f0045896",
          "message": "feat: deregister the console agent on destroy and look up its id for ontap-cluster (merges PR #1638, addresses #1629)\n\nThe console-connector blueprint now has an on_destroy handler: with the\nservice-account inputs set, it lists the Console's agents, matches those\nwhose callback address is the package's ip_address (exact host match),\nand deletes each one, so a rebuild no longer leaves stale agents. It runs\nafter the VM is gone, skips without the inputs, and fails the destroy\nwith the agent ID and the manual UI path when the Console refuses.\n\nontap-cluster gains an optional console_agent_address input; with\nconsole_agent_id empty, discovery and removal look up the single active\nagent at that address. Both use the agents-mgmt endpoints the Console web\nUI uses (undocumented). Docs drop the manual deregistration step and fix\nthe wrong system/about hint for the agent ID.\n\nAddresses #1629\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-23T17:59:55Z",
          "tree_id": "224707d4247c89da94ebcf54c84d5f532c99de9f",
          "url": "https://github.com/endavis/infrafoundry/commit/4d931d351bdcb110dcc6c6a3a480b978f0045896"
        },
        "date": 1795456887702,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 96.7684594865189,
            "unit": "iter/sec",
            "range": "stddev: 0.0004589597800650452",
            "extra": "mean: 10.333945639997637 msec\nrounds: 100"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 15599.488322511117,
            "unit": "iter/sec",
            "range": "stddev: 0.000010863843400251696",
            "extra": "mean: 64.10466672531383 usec\nrounds: 17043"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "c7fe5e4cb3220edcbba7bdfc18838e5954444e51",
          "message": "fix: handle stale aiqum data sources and started deletions (merges PR #1640, addresses #1639)\n\nregister skipped the add whenever any data source matched the cluster by\naddress or name, so a rebuilt cluster stayed unmonitored behind the old\ncluster's source (status error, deletion in progress). It now skips only\na healthy match: a pending deletion is waited out (bounded), a source in\nerror is deleted and waited out, then the cluster is added.\n\nremove reported a failure when AIQUM answered the DELETE with HTTP 500\nalthough it had started the deletion. After a failed DELETE it now reads\nthe sources back and counts gone or deletion-in-progress as removed, and\nit no longer re-deletes a source that is already being deleted.\n\nAddresses #1639\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-23T19:34:45Z",
          "tree_id": "bc9ac92680933fe07c942f5321ba11bf2e5550df",
          "url": "https://github.com/endavis/infrafoundry/commit/c7fe5e4cb3220edcbba7bdfc18838e5954444e51"
        },
        "date": 1795462575274,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 56.60707751205457,
            "unit": "iter/sec",
            "range": "stddev: 0.0004797142668737773",
            "extra": "mean: 17.665635534479737 msec\nrounds: 58"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10807.402809757594,
            "unit": "iter/sec",
            "range": "stddev: 0.000006940674599524702",
            "extra": "mean: 92.5291689042198 usec\nrounds: 12066"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "b927fe9f919366ce8ac76700c6ded8f10e6bcc21",
          "message": "fix: notice a failed aiqum deletion instead of waiting it out (merges PR #1642, addresses #1641)\n\nwait_gone now treats a listed data source whose deletion reports failed\nas finished: it retries the DELETE once, restarts the deadline so the\nretried deletion gets a full wait, and raises a failure error (with\nAIQUM's status message and the advice to remove the source by hand) if\nthe retry fails too. A failed deletion already shown before this wait,\nor unchanged since a DELETE it issued, is the previous operation and is\nignored until the source reports a different one.\n\nDELETE_WAIT rises from 600 to 900 seconds: AIQUM's own deletion gives\nup after about 10 minutes, so a wait of the same length could miss it.\n\nAddresses #1641\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-23T20:44:05Z",
          "tree_id": "1e9dde677b9900e302062e087ccc03055c6c71e1",
          "url": "https://github.com/endavis/infrafoundry/commit/b927fe9f919366ce8ac76700c6ded8f10e6bcc21"
        },
        "date": 1795466726649,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 45.939040764923696,
            "unit": "iter/sec",
            "range": "stddev: 0.0006781660915395867",
            "extra": "mean: 21.767977374998654 msec\nrounds: 48"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7806.846332720227,
            "unit": "iter/sec",
            "range": "stddev: 0.000009953774695231741",
            "extra": "mean: 128.09269676652633 usec\nrounds: 8350"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "b0d63feee039e367ed193ae2e5b0445801f87c2b",
          "message": "fix: skip ontap cluster create when the cluster already exists (merges PR #1644, addresses #1643)\n\nA re-run of the ontap-cluster setup handler on a built cluster ran the\nwhole playbook again: serial setup hard-stopped both nodes and cluster\ncreate ran on node 1, which destroyed the cluster.\n\nThe serial-setup and cluster-setup playbooks now probe the cluster\nmanagement address first (new ontap-cluster-probe role). A matching\ncluster name skips node 1's serial setup and cluster create; node 2 is\nskipped too when its management address is already a cluster node. No\nanswer means nothing exists yet and setup runs as before. Any other\nanswer (another name, refused credentials, TLS or HTTP errors) stops\nthe run before either node is touched. The decision lives in a filter\nplugin so it is unit-tested without Ansible.\n\nAs a backstop, the create and join expect scripts refuse to run\ncluster setup when the console prompt already shows the configured\ncluster name; a bare prompt still runs setup.\n\nAddresses #1643\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-23T21:24:22Z",
          "tree_id": "95b208d5811eebaee5ac76b5d5296d16036fb2d6",
          "url": "https://github.com/endavis/infrafoundry/commit/b0d63feee039e367ed193ae2e5b0445801f87c2b"
        },
        "date": 1795469147841,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 55.362172411641176,
            "unit": "iter/sec",
            "range": "stddev: 0.001088531220669316",
            "extra": "mean: 18.06287500000139 msec\nrounds: 59"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10933.98845232202,
            "unit": "iter/sec",
            "range": "stddev: 0.0000050516252468407585",
            "extra": "mean: 91.45793452778275 usec\nrounds: 12112"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "f82d3645903d00af8c848f6ea3505464657de480",
          "message": "fix: deregister the ontap cluster before its vms are destroyed (merges PR #1647, addresses #1646)\n\nThe ontap-cluster blueprint removed the cluster from AIQUM and the\nNetApp Console in its on_destroy handler, which runs after terraform\ndestroy. AIQUM's data-source deletion needs the cluster reachable, so\nit timed out and left a stale source that later DELETEs could not\nremove, breaking the next registration at the same address.\n\nAdd a package-level on_destroying event (alias of RESOURCE_DELETING):\nthe destroy orchestrator emits it once per package-variables group\nafter confirmation and before any provider is destroyed, with the\npackage variables and requires semantics of on_destroy. A handler that\nfails with abort stops the destroy before terraform runs. The\nper-resource RESOURCE_DELETING emits become resource-scoped, matching\nRESOURCE_DELETED.\n\nontap-cluster uses it: a new pre-destroy script removes the cluster\nfrom the Console, then from AIQUM with ontap-aiqum-register.py\n--remove --wait, which waits for AIQUM's deletion to finish. It runs\nwith continue_on_error; on_destroy stays as the fallback and finds\nnothing when the pre-destroy removal succeeded.\n\nAddresses #1646\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-24T10:22:32Z",
          "tree_id": "452cab2e8a4ee01d9cdb57d1f6fe140c87e709a3",
          "url": "https://github.com/endavis/infrafoundry/commit/f82d3645903d00af8c848f6ea3505464657de480"
        },
        "date": 1795515839128,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 96.0039713150438,
            "unit": "iter/sec",
            "range": "stddev: 0.0015360141864816394",
            "extra": "mean: 10.416235769231145 msec\nrounds: 104"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 16410.86133574803,
            "unit": "iter/sec",
            "range": "stddev: 0.000003625152861045831",
            "extra": "mean: 60.935253765241725 usec\nrounds: 17595"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "a6b429970c63a7e2d99c0d22a19e689b24f2c44a",
          "message": "feat: export the aiqum certificate for ontap-cluster to trust (merges PR #1649, addresses #1648)\n\n* feat: export the aiqum certificate for ontap-cluster to trust\n\nThe aiqum blueprint generates a new self-signed HTTPS certificate on\nevery build, while ontap-cluster verifies AIQUM against a fixed PEM\npath the user had to refresh by hand after each rebuild.\n\nNew aiqum input aiqum_cert_export (empty: unchanged). When set, the\nsetup script fetches the certificate AIQUM serves on the VM through the\nhost-key-pinned SSH channel (a stdlib helper piped to the VM's python3),\ncompares it with the certificate served over the network, and writes it\natomically to that path; a mismatch fails without touching the file. A\nrelative path is rejected before the install starts. On jumphost runs\nthe handler's outputs entry copies the file back to the controller.\n\nScriptHandler skips an outputs entry whose source and dest both render\nempty, so an unset optional output no longer warns. ontap-cluster's\nAIQUM registration expands ~ in aiqum_ca_cert and names\naiqum_cert_export when the file is missing.\n\nAddresses #1648\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* fix: require tls 1.2 or newer when reading the aiqum certificate\n\nThe certificate-export helper's TLS client context set no minimum\nprotocol version, so TLS 1.0 and 1.1 were allowed. Move the context\ninto client_context() and set its minimum to TLS 1.2; verification\nstays off on purpose because the self-signed certificate is what is\nbeing learned and is trusted only after the two copies match.\n\nAddresses #1648\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-24T10:30:48Z",
          "tree_id": "097a9d406e55b5e18b3db0cb9a6d32911555c407",
          "url": "https://github.com/endavis/infrafoundry/commit/a6b429970c63a7e2d99c0d22a19e689b24f2c44a"
        },
        "date": 1795516339087,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 68.66042490637352,
            "unit": "iter/sec",
            "range": "stddev: 0.0008022207174892779",
            "extra": "mean: 14.564430694444674 msec\nrounds: 72"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12890.080821890213,
            "unit": "iter/sec",
            "range": "stddev: 0.000005952565565329157",
            "extra": "mean: 77.57903257687714 usec\nrounds: 13660"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "fe73d38e723ad4712221de8bff790e15fffc96fe",
          "message": "fix: retry an empty bw unlock after a sync instead of failing the run (merges PR #1651, addresses #1609)\n\nbw unlock --raw sometimes exits 0 with no session key and leaves the\nvault locked. Reproduced against a self-hosted server: retrying the\nunlock alone stayed empty, while a bw sync run while still locked\nfollowed by one more unlock returned a key, without a second login.\n\nOn an empty unlock the session now pauses, runs bw sync without a\nsession key and unlocks again, at most three unlock attempts. A sync\nthat exits non-zero is recorded and the loop goes on; a timeout still\npropagates. If every attempt is empty, the error names the attempt\ncount, the vault state from bw status (limited to known states, else\nunknown), any failed retry sync exit codes and a master-password\nhint; stderr and values are never included. Login is never retried,\nsince extra logins count towards the server's rate limit.\n\nThe bw stub gains count-driven modes for empty unlocks and syncs while\nlocked; the Vaultwarden docs describe the retry and the new message.\n\nAddresses #1609\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-24T11:47:13Z",
          "tree_id": "14bdc7ca37131092dfb754132781d9dc60640a5a",
          "url": "https://github.com/endavis/infrafoundry/commit/fe73d38e723ad4712221de8bff790e15fffc96fe"
        },
        "date": 1795520922244,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 65.32991266999625,
            "unit": "iter/sec",
            "range": "stddev: 0.0014585658275465348",
            "extra": "mean: 15.306923874999534 msec\nrounds: 72"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12476.73330568863,
            "unit": "iter/sec",
            "range": "stddev: 0.000010810975362447279",
            "extra": "mean: 80.14918452605387 usec\nrounds: 13597"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "94184e55fc29d27f3ba5c13d81ac81253cbebf0e",
          "message": "feat: verify ontap rest certificates against a configured ca (merges PR #1652, addresses #1645)\n\n* feat: verify ontap rest certificates against a configured ca\n\nAdd an optional ontap_ca_cert input to the ontap-cluster blueprint. A new\ngroup_vars/all.yml beside the playbooks derives ontap_validate_certs and\nontap_tls_environment from it, so every call site follows one definition:\nuri tasks pass it as ca_path, and the netapp.ontap modules, which take no\nCA option, get it through REQUESTS_CA_BUNDLE and SSL_CERT_FILE.\n\nUnset, verification stays off as before. A set path that is not a file\nstops the run before any play touches the cluster, and the cluster probe\nreports an untrusted certificate as its own conflict naming ontap_ca_cert.\nThe hard-coded validate_certs: false in the cluster setup playbook is gone.\n\nAddresses #1645\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* test: require tls 1.2 on the ontap ca test server\n\nAddresses #1645\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-24T12:16:02Z",
          "tree_id": "da094f1efa65c4ab7e41f1d10ccb00e70928787a",
          "url": "https://github.com/endavis/infrafoundry/commit/94184e55fc29d27f3ba5c13d81ac81253cbebf0e"
        },
        "date": 1795522626955,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 45.74830015669362,
            "unit": "iter/sec",
            "range": "stddev: 0.0004783975373909039",
            "extra": "mean: 21.858735659573703 msec\nrounds: 47"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7860.970355291782,
            "unit": "iter/sec",
            "range": "stddev: 0.000010927707845259936",
            "extra": "mean: 127.21075831647534 usec\nrounds: 8387"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "fa956bfa037d71dca60a1dcc5a18fdc2319a4d1f",
          "message": "feat: pin the openwrt-vm ssh host key (merges PR #1653, addresses #1650)\n\nThe openwrt-vm VM generated a fresh dropbear host key on every build and\nnothing recorded it, so a rebuild broke known_hosts. It now opts into the\nADR-0032 host-key pin with ssh_host_key format: dropbear.\n\n- ssh_host_keys: a dropbear format for HostKeySpec, a stdlib conversion of\n  the pinned OpenSSH ed25519 key to dropbear's 83-byte format, and checks\n  that report an unconvertible or mismatched key without key material.\n- package loader: derives ssh_host_keys_dropbear (<name>=<hex>) only for\n  resources that opt in. No cloud-init fragment or Terraform secret is\n  added for them.\n- bootstrap: writes the key over the serial console in 16-byte printf\n  chunks with the log file closed, checks its length and that dropbearkey\n  -y prints the pinned public key, then limits dropbear to that key with\n  its keyfile list. The rendered expect script is removed in an always:\n  step and its tasks use no_log.\n- post-terraform script: fails early without a pin, verifies the VM with\n  strict checking against only its pinned key, fails at once on a\n  mismatch naming --regenerate, and fails if an RSA or ECDSA key is still\n  served.\n- ADR-0032 records the scoped exception: for format: dropbear the private\n  key reaches that package's script environment.\n\nBREAKING CHANGE: an openwrt-vm package without a pinned host key now fails\ninfra plan. Run `foundry secrets host-keys --env <env>` first; a deployed\nVM is pinned from the key it presents now.\n\nAddresses #1650\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-24T13:04:55Z",
          "tree_id": "800d13cbaad35f00020814c59e37e4d843dc931c",
          "url": "https://github.com/endavis/infrafoundry/commit/fa956bfa037d71dca60a1dcc5a18fdc2319a4d1f"
        },
        "date": 1795525570938,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 46.825357712914645,
            "unit": "iter/sec",
            "range": "stddev: 0.0006616950117612982",
            "extra": "mean: 21.355950041662908 msec\nrounds: 48"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7805.500476051798,
            "unit": "iter/sec",
            "range": "stddev: 0.000008431186723517232",
            "extra": "mean: 128.114783038976 usec\nrounds: 8278"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "8b23bf6e3b31f8b89a7dbca593fb93da998475aa",
          "message": "feat: configurable qemu guest agent timeout for proxmox vms (merges PR #1654, addresses #1623)\n\nA Proxmox VM with agent: 1 renders agent { enabled = true } with no\ntimeout, so the bpg provider waits its 15-minute default for the guest\nagent on every create and interface refresh. When the agent never starts\nin the guest, each operation stalls that long.\n\nAdd an optional agent_timeout on vm resources, rendered as the agent\nblock's timeout attribute (a string in the bpg 0.118.0 schema) only when\nset. The validator rejects a value that is not a Terraform duration\n(<number><s|m|h>, combined forms allowed) and agent_timeout without the\nagent enabled. Without the field the rendered output is unchanged.\n\nAddresses #1623\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-24T13:25:43Z",
          "tree_id": "33c8887e5a0201bb2490a11f530101a958251686",
          "url": "https://github.com/endavis/infrafoundry/commit/8b23bf6e3b31f8b89a7dbca593fb93da998475aa"
        },
        "date": 1795526824597,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 51.78987736301152,
            "unit": "iter/sec",
            "range": "stddev: 0.00047455768682559495",
            "extra": "mean: 19.308792584903916 msec\nrounds: 53"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9695.254243413476,
            "unit": "iter/sec",
            "range": "stddev: 0.000007930983269729984",
            "extra": "mean: 103.14324667445989 usec\nrounds: 10374"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "f45480b298a4a4e944977f0aecc3ccfed62a2243",
          "message": "feat: manage several openwrt devices per environment (merges PR #1657, addresses #1656)\n\nThe OpenWrt provider handled one device per environment. Adopt the\nprovider-instance model of ADR-0024/ADR-0030: provider_settings.openwrt\n.devices maps names to per-device settings (address per device; SSH and\ntimeouts as shared defaults an entry overrides), primary keeps the id\nopenwrt and every other device is openwrt@<name>.\n\n- provider_instances: an openwrt spec. Its \"device\" selector is not\n  exclusive, because device: is also an ordinary field of tailscale and\n  opnsense entries; firewall: and cluster: keep their strict error.\n- loaders: a generic file-level selector helper (cluster, device) and a\n  package manifest device:, so a resource picks its device by entry,\n  file or manifest, else the primary.\n- provider, validator and runner resolve settings per device: each gets\n  its own inventory and HostKeyAlias, doctor results are labelled with\n  the device, and runner output reads openwrt_ansible[<name>].\n- -P openwrt expands to every declared device with resources.\n- ADR-0035 records the deltas from ADR-0024/ADR-0030; ADR-0028 points\n  to it.\n\nFlat single-device settings are unchanged, and converting them to\ndevices: with the same primary keeps the state rows.\n\nAddresses #1656\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-24T13:54:14Z",
          "tree_id": "6b2145a0e8b9f0e988320b51998fb4fb3d0fc357",
          "url": "https://github.com/endavis/infrafoundry/commit/f45480b298a4a4e944977f0aecc3ccfed62a2243"
        },
        "date": 1795528517500,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 47.03671751726755,
            "unit": "iter/sec",
            "range": "stddev: 0.00038283004573391765",
            "extra": "mean: 21.259986937500308 msec\nrounds: 48"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7912.790460958124,
            "unit": "iter/sec",
            "range": "stddev: 0.000008508538072039257",
            "extra": "mean: 126.37766726340362 usec\nrounds: 8379"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "7fbdd4fb78d7f2c3ad9449bd53bbc71f58bb27c8",
          "message": "feat: keep gl.inet firmware at the vendor's latest release (merges PR #1658, addresses #1655)\n\nGL.iNet routers managed through the OpenWrt provider had no way to take\nthe vendor's firmware updates; they were applied by hand in the web UI.\nAdd a glinet.firmware resource that tracks the vendor's latest release\n(no version pinning) through the router's own online upgrade.\n\n- infra plan logs in once per device over the router's JSON-RPC API and\n  reports \"up to date\" or \"current -> version_new\". A failed check is a\n  warning, never a plan failure, and drift runs skip it. infra apply\n  never upgrades; a firmware-only device skips the ansible pass.\n- foundry provider openwrt upgrade --env <env> [--device <name>] [--yes]\n  holds the environment lock, checks every selected device, asks once,\n  then upgrades one device at a time with settings kept: re-check the\n  offer, upgrade_online, poll the status codes, wait for the reboot,\n  verify the SSH host key and the new version. The first failure stops\n  the run before the next router is touched. It re-plans afterwards.\n- HTTPS to the router is pinned to a per-device SHA-256 certificate\n  fingerprint, checked before any request byte is sent; verify_ssl:\n  false is a per-device, documented-unsafe opt-out. The admin password\n  is a secret:// setting. Login is never retried (the router locks out).\n- crypt (MD5/SHA-256/SHA-512) is implemented in pure Python: Python 3.13\n  has no crypt module and no dependency is added.\n- ADR-0036 records the design; ADR-0028 and ADR-0005 link to it.\n\nAddresses #1655\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-24T14:23:33Z",
          "tree_id": "28d503bf3679595383499a0d92232b89f3f4c5ee",
          "url": "https://github.com/endavis/infrafoundry/commit/7fbdd4fb78d7f2c3ad9449bd53bbc71f58bb27c8"
        },
        "date": 1795530270457,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 74.26381100271873,
            "unit": "iter/sec",
            "range": "stddev: 0.0007454805397155902",
            "extra": "mean: 13.46550879220824 msec\nrounds: 77"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 14140.8113192068,
            "unit": "iter/sec",
            "range": "stddev: 0.000005735601498053135",
            "extra": "mean: 70.71730026138931 usec\nrounds: 16066"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "ac247fc8faf4de7bf1698a74fffb6a740d683895",
          "message": "fix: openwrt firmware upgrade host-key probe fails on routers without key ssh (merges PR #1661, addresses #1659)\n\nThe post-upgrade probe ran ssh in BatchMode and required exit 0, so a\nGL.iNet router that accepts only password SSH always failed it, after\nthe firmware had already been flashed. A glinet.firmware device does\nnot otherwise need key-based SSH.\n\nThe probe now switches authentication off (PreferredAuthentications=\nnone, no identity file) and still checks the host key strictly under\nthe settings address. The key is verified during the key exchange,\nbefore authentication, so exit 0 or \"Permission denied\" both prove it\nmatched. A host-key failure fails at once with the host-key hint, and\nany other failure, such as a refused connection, still fails. Doctor's\nssh call is unchanged.\n\nAddresses #1659\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-24T16:24:54Z",
          "tree_id": "85b5b9a1abd78707654120783f3d380bcd0fbc2d",
          "url": "https://github.com/endavis/infrafoundry/commit/ac247fc8faf4de7bf1698a74fffb6a740d683895"
        },
        "date": 1795537586970,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 59.83199262786152,
            "unit": "iter/sec",
            "range": "stddev: 0.0004634759878813772",
            "extra": "mean: 16.713466426226585 msec\nrounds: 61"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 11382.858924698394,
            "unit": "iter/sec",
            "range": "stddev: 0.0000049343586935957205",
            "extra": "mean: 87.85139187047392 usec\nrounds: 12448"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "efc13349b77898e8568fe60f4d48e1f330861aa9",
          "message": "fix: glinet.firmware entries without config fail validation (merges PR #1662, addresses #1660)\n\nThe package loader uses the whole entry as the config when a\nresource-centric entry has no config: key, so the documented\nglinet.firmware entry (provider, type, name, device and no config)\nfailed with \"takes no fields; unknown field(s): device, provider,\ntype\".\n\nThe firmware check now ignores the loader's entry-level keys: name,\nprovider, type, events, import_id and the instance selector keys\n(taken from SELECTOR_KEYS, not hard-coded). Any other key is still\nrejected, including a field under an explicit config:. The generic\nloader is unchanged.\n\nAddresses #1660\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-24T17:02:06Z",
          "tree_id": "30d27d6bbd9e3af0c2404ee48d82092797988d27",
          "url": "https://github.com/endavis/infrafoundry/commit/efc13349b77898e8568fe60f4d48e1f330861aa9"
        },
        "date": 1795539800918,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 48.610176040357445,
            "unit": "iter/sec",
            "range": "stddev: 0.00023542756197095547",
            "extra": "mean: 20.57182428571692 msec\nrounds: 49"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 8001.143563722501,
            "unit": "iter/sec",
            "range": "stddev: 0.000008633746958729582",
            "extra": "mean: 124.98213437064662 usec\nrounds: 8484"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "a4adc00e20ee1320615046e027f110f41a48082d",
          "message": "fix: retry the gl.inet post-reboot host-key probe until the deadline (merges PR #1664, addresses #1663)\n\nThe firmware upgrader checked the SSH host key once, as soon as the\nweb UI answered after the reboot. A router whose SSH on the managed\naddress is served by another daemon (Tailscale SSH) can briefly\nanswer with a different key while it boots, so a correct upgrade was\nreported as failed and the version check never ran.\n\nThe post-reboot probe now retries on any failure until the upgrade's\nexisting deadline and passes only when the pinned key is presented.\nAt the deadline the last failure is raised as before. The version\ncheck runs only after the probe passes.\n\nAddresses #1663\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-24T21:38:04Z",
          "tree_id": "4dcc1979839048e3792ea2e41b4a848c58de00f1",
          "url": "https://github.com/endavis/infrafoundry/commit/a4adc00e20ee1320615046e027f110f41a48082d"
        },
        "date": 1795556367807,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 46.79819648174188,
            "unit": "iter/sec",
            "range": "stddev: 0.000211959377951539",
            "extra": "mean: 21.368344833334458 msec\nrounds: 48"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7882.245647756101,
            "unit": "iter/sec",
            "range": "stddev: 0.000010793654994219063",
            "extra": "mean: 126.86739854202308 usec\nrounds: 8368"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "b2c0bab461aa8ed1fad5169645fe06125c0218b0",
          "message": "fix: routeros-chr blueprint sets no dns server (merges PR #1667, addresses #1666)\n\nA CHR built with a static mgmt_ip had a route but no DNS server, so\nanything needing name resolution on the router failed, including the\nRouterOS update check.\n\nThe blueprint takes an optional mgmt_dns (a comma-separated list sets\nseveral), copied from openwrt-vm. With mgmt_ip set, the bootstrap runs\n/ip dns set servers=<list>. Setting mgmt_dns without mgmt_ip fails the\ninput check, since DHCP supplies DNS in that case.\n\nAddresses #1666\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-25T09:01:48Z",
          "tree_id": "f79afa4bfef0f899c3895f36cc1f6f1ea689eedc",
          "url": "https://github.com/endavis/infrafoundry/commit/b2c0bab461aa8ed1fad5169645fe06125c0218b0"
        },
        "date": 1795597380935,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 104.64110621333373,
            "unit": "iter/sec",
            "range": "stddev: 0.00006817614808269432",
            "extra": "mean: 9.556473896226612 msec\nrounds: 106"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 17042.004329766336,
            "unit": "iter/sec",
            "range": "stddev: 0.0000024417977048763875",
            "extra": "mean: 58.67854394646261 usec\nrounds: 17783"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "585e760fc482eeb0541f42931317c95b0059aade",
          "message": "feat: keep mikrotik routeros at the latest release of a channel (merges PR #1668, addresses #1665)\n\nA system.package.update resource marks the device whose RouterOS\nfollows the latest release of an update channel (stable by default;\nno version pinning). infra plan checks for updates read-only and\nreports \"up to date\" or \"current -> new available\", plus pending\nRouterBOARD firmware; a failed check is a warning. apply, destroy and\ndrift never install, flash or reboot.\n\nfoundry provider mikrotik upgrade --env <env> [--yes] [--lock-timeout]\nholds the environment lock, checks read-only, asks once and runs two\nstages, each with its own upgrade_timeout deadline: RouterOS install,\nwait for the reboot and verify the version; then, when the RouterBOARD\nfirmware lags, routerboard/upgrade, reboot, wait and verify. A device\nwithout RouterBOARD firmware (a CHR) skips the second stage. Success\nis proven by polling and re-reading versions, not by write replies.\nNothing is written before the prompt; a channel mismatch is switched\nonly after confirmation. The provider gets its plugin entry point and\nregister_cli so the command exists.\n\nVerified live on a RouterOS 7.25.1 CHR: upgraded to 7.25.2 with one\nreboot, the RouterBOARD stage skipped (API 400 on a CHR), the channel\nset endpoint and the up-to-date status string confirmed. The\nRouterBOARD upgrade and reboot calls need hardware and are marked\nunverified in the docs and ADR-0037.\n\nAddresses #1665\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-25T09:13:49Z",
          "tree_id": "3debb665f986a9c1c99fe70efa5ba1284d413e5e",
          "url": "https://github.com/endavis/infrafoundry/commit/585e760fc482eeb0541f42931317c95b0059aade"
        },
        "date": 1795598097272,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 72.47106064429339,
            "unit": "iter/sec",
            "range": "stddev: 0.0010126692693775568",
            "extra": "mean: 13.79861135065012 msec\nrounds: 77"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13003.314546962176,
            "unit": "iter/sec",
            "range": "stddev: 0.000008348305699553769",
            "extra": "mean: 76.9034692184401 usec\nrounds: 15545"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "66fcfd15bc98ac8aeaf974b26b38657170e5e2d1",
          "message": "feat: qnap switch provider with firmware tracking (merges PR #1672, addresses #1669)\n\nAdd a qnap provider for QNAP QSW-M managed switches, one per\nenvironment, over the JSON API the switch's web UI uses (/api/v1; no\nofficial API documentation exists, so the client checks every reply's\nenvelope and shape and reports drift by endpoint).\n\n- Client: session login with a base64 password and a Bearer token,\n  one attempt only (lockout behaviour is unknown), logout in a\n  finally; the password, encoded password and token never reach a log,\n  an error or a repr. TLS is pinned by tls_fingerprint through a new\n  shared core/tls_pin.py; verify_ssl: false is the logged opt-out.\n- Resource firmware.update: infra plan checks read-only and reports\n  up to date or current -> new available. The check is skipped with a\n  warning when the switch has no DNS server, and a slow or failed\n  check is a warning bounded by check_timeout (default 90 s).\n- Runner qnap_rest: report-only; apply, destroy and drift never write.\n- foundry provider qnap upgrade --env <env> [--yes] [--lock-timeout]:\n  lock, check, one prompt, refuse on a firmware anomaly, start the\n  online install, follow firmware/status, wait for the reboot via the\n  unauthenticated /api/live, log in again and verify the version.\n- Plugin entry point and register_cli; ADR-0038; provider docs.\n\nVerified against a real switch, read-only: infra doctor logs in,\nreads firmware/info and logs out; infra plan runs the check and turns\nits timeout into a warning. The install path, the update check's reply\nand the progress values are unverified until a maintenance window.\n\nAddresses #1669\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-25T10:02:47Z",
          "tree_id": "9bf7ecc0fc57a901e8dd313611daeb94ee0bde42",
          "url": "https://github.com/endavis/infrafoundry/commit/66fcfd15bc98ac8aeaf974b26b38657170e5e2d1"
        },
        "date": 1795601084412,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 73.49239308929398,
            "unit": "iter/sec",
            "range": "stddev: 0.00043171603353271324",
            "extra": "mean: 13.606850423076985 msec\nrounds: 78"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13678.44366478184,
            "unit": "iter/sec",
            "range": "stddev: 0.0000061817127223630746",
            "extra": "mean: 73.10773246628342 usec\nrounds: 15456"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "1857f581740a20381d129f46622c82cc1cfcb501",
          "message": "feat: back up qnap switch config with infra collect (merges PR #1674, addresses #1670)\n\nAdd a read-only qnap-qsw-rest collector for QNAP QSW-M switches that\nreuses the QNAP provider's client (ADR-0038). One run logs in once,\nreads the configuration endpoints the web UI uses (VLANs, ports, LACP,\nRSTP, LLDP, QoS, ACLs, IGMP, mirroring, IP, DNS, SNTP, HTTPS, SNMP,\nusers) and always logs out. Each endpoint becomes one normalized JSON\ndocument; status and statistics endpoints (ports/group counters,\nlacp/info, */status) are excluded so change detection only flags real\nconfiguration changes.\n\n- Endpoints the firmware does not serve (an HTML fall-through or an\n  API error) are listed in unavailable.json and do not fail the run;\n  system/info, firmware/info and vlan are required, so an API change\n  cannot silently write an empty backup.\n- system-info, users, snmp-community and snmp-security are stored\n  SOPS-encrypted, as the other collectors store full exports.\n- The native system/config export is opt-in (options.native_export):\n  it is not byte-stable between runs, so it would report a change on\n  every collect. QnapClient gains get_raw for it.\n- settings_from_mapping takes an optional `where` so collector errors\n  name the device; codespell ignores the vendor path `vlan/indexs`.\n\nVerified live, read-only, on a QSW-M switch: two consecutive collects\nreport no changes, and unavailable.json lists the four endpoints this\nfirmware does not serve.\n\nAddresses #1670\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-25T10:25:18Z",
          "tree_id": "45429c889473a6f129ce9dad0e42dc7f5e1c6380",
          "url": "https://github.com/endavis/infrafoundry/commit/1857f581740a20381d129f46622c82cc1cfcb501"
        },
        "date": 1795602384363,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 73.09598232489056,
            "unit": "iter/sec",
            "range": "stddev: 0.0005348849701170375",
            "extra": "mean: 13.68064246753383 msec\nrounds: 77"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13939.6264803169,
            "unit": "iter/sec",
            "range": "stddev: 0.000004510069631405445",
            "extra": "mean: 71.73793368222779 usec\nrounds: 15667"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "4d45848079c4b524f8058f6251948493ff23cd4e",
          "message": "feat: manage qnap switch vlans and lacp groups (merges PR #1676, addresses #1671)\n\nAdd vlan and lacp.group resources to the QNAP provider, planned and\napplied by the qnap_rest direct runner (ADR-0039):\n\n- full-list VLAN membership: a declared tagged/untagged list replaces,\n  an omitted one is kept, and a port is untagged in at most one VLAN\n- deletes limited to the managed set or absent: true (ADR-0018);\n  undeclared objects are reported as unmanaged (kept)\n- fail-closed lock-out checks around the management VLAN and\n  protected_ports, with an allow_lockout_risk override\n- ordered write phases, then a liveness poll and a read-back that\n  fails the apply when the switch differs from the planned end state\n- drift (add-only) runs report changes and never delete\n\nVerified on a switch by creating an unused empty VLAN and deleting it.\nThat check corrected two web-UI-derived assumptions: DELETE vlan takes\na list of string keys, and an empty VLAN reads back as \"val\": null.\nPort settings are deferred to #1675.\n\nAddresses #1671\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-25T11:12:56Z",
          "tree_id": "1f0d42842550294932215d4bf9599a5e7cc973f1",
          "url": "https://github.com/endavis/infrafoundry/commit/4d45848079c4b524f8058f6251948493ff23cd4e"
        },
        "date": 1795605253081,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 60.04320238342125,
            "unit": "iter/sec",
            "range": "stddev: 0.00039611655355649373",
            "extra": "mean: 16.65467463934125 msec\nrounds: 61"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 11117.268483377393,
            "unit": "iter/sec",
            "range": "stddev: 0.000005030700886857292",
            "extra": "mean: 89.95015290808223 usec\nrounds: 12138"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "16177cfb43ffe85606197de679278f4a2b3daa2b",
          "message": "refactor: move gl.inet tls pinning onto core tls_pin (merges PR #1677, addresses #1673)\n\nThe GL.iNet client kept its own copy of the certificate-pinning code\n(TLS context, pinned HTTPS connection, fingerprint normalization) next\nto the generalized one in core/tls_pin.py. Two copies of a security\ncheck can drift apart.\n\nGL.iNet now imports them from core/tls_pin.py and passes an on_mismatch\nfactory that raises GlinetTlsPinError with the same message. The names\nstay importable from the GL.iNet modules. Settings keys, defaults and\nbehaviour are unchanged; only the unreachable non-TLS branch now raises\nthe mismatch message instead of a separate one.\n\nAddresses #1673\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-25T13:34:20Z",
          "tree_id": "2f738a73b14015d610ede932775a15b52ac5bab7",
          "url": "https://github.com/endavis/infrafoundry/commit/16177cfb43ffe85606197de679278f4a2b3daa2b"
        },
        "date": 1795613746895,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 69.48100358975967,
            "unit": "iter/sec",
            "range": "stddev: 0.00039442576749872647",
            "extra": "mean: 14.39242308450742 msec\nrounds: 71"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13174.341852067098,
            "unit": "iter/sec",
            "range": "stddev: 0.000004640061345803302",
            "extra": "mean: 75.90512006055897 usec\nrounds: 13893"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "8799b5b97d5759390706bdce4a702d97ec9504de",
          "message": "feat: manage qnap switch port settings (merges PR #1678, addresses #1675)\n\nAdd a port resource to the QNAP provider, following the ADR-0039 model.\n\n- Fields: alias, shutdown, speed (auto or fixed), duplex, flow_control,\n  fec and mtu. Only declared fields are compared and written; physical\n  ports only. A port is never created or deleted, and a row that\n  leaves the YAML is released.\n- Write: PUT portlist with the body traced from the web UI, an array\n  of {idx, data} where data is the port's whole live row with the\n  edits applied. It runs in new phases H (settings) and I (MTU) after\n  the VLAN and LACP writes.\n- Lock-out: shutting down a watched port (protected_ports, else the\n  management VLAN's members), or changing its speed, duplex or FEC, is\n  refused, and so is any MTU change. allow_lockout_risk overrides.\n- Read-back compares the declared fields and warns when an MTU write\n  spread to undeclared ports.\n\ncount_ports no longer counts the LACP interface rows that GET ports\nreturns. They had let VLAN validation accept port numbers that do not\nexist.\n\nVerified on a switch by changing one port's alias and changing it\nback.\n\nAddresses #1675\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-25T15:02:37Z",
          "tree_id": "17a90e76217a9f552f4d25b1ef7af087a5ba6b36",
          "url": "https://github.com/endavis/infrafoundry/commit/8799b5b97d5759390706bdce4a702d97ec9504de"
        },
        "date": 1795619047651,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 55.7168556427876,
            "unit": "iter/sec",
            "range": "stddev: 0.0006524700170335591",
            "extra": "mean: 17.9478900677958 msec\nrounds: 59"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10816.032723770599,
            "unit": "iter/sec",
            "range": "stddev: 0.0000068964656059640535",
            "extra": "mean: 92.45534157845891 usec\nrounds: 12088"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "320548690957dd05a72e7fba7db867a60a40a28a",
          "message": "feat: issue let's encrypt certificates and install them on hosts (merges PR #1690, addresses #1682)\n\n* feat: issue let's encrypt certificates and install them on hosts\n\nAdd an ACME issuer to InfraFoundry (PR 1 of 3 for #1682, ADR-0040).\n\n- acme provider with a certificate resource, declared in a package.\n  Names are per-name by default and wildcards are allowed; key type\n  ec-p256 or rsa-2048. Schema checks run offline in plan, apply and\n  doctor.\n- core/certs: an ACME client built on the acme library, Cloudflare\n  DNS-01 (TXT records tagged and always removed, stale ones cleaned\n  up), propagation checked over DNS-over-HTTPS, and atomic SOPS storage\n  of the certificate in the package's secrets.yaml and of the account\n  key in the environment's.\n- An optional InstallsCertificate provider hook. host implements it\n  over SSH: files written next to their target, swapped into place,\n  then the reload runs; a failed reload restores the old files. An\n  optional TLS check confirms the served leaf.\n- foundry certs status and foundry certs issue. issue holds the\n  environment lock and continues past a failure, and a stored but\n  uninstalled certificate gets an install-only retry.\n- acme_certificates are kept out of template variables, like\n  ssh_host_keys.\n\nNew runtime dependencies: acme and cryptography.\n\nVerified against Let's Encrypt staging: a certificate was issued with\nDNS-01 and installed and checked on a host, and the challenge records\nwere removed. The live run found the naive-deadline bug fixed here.\n\nAddresses #1682\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* fix: address ci findings on acme certificates\n\n- Pin the verify probe's TLS context to TLS 1.2 or newer (CodeQL).\n- Match the Cloudflare host by parsed hostname in the CLI test fake (CodeQL).\n- Drop nosec comments for B101, which bandit skips, and in a test file\n  bandit never reads (test_security_triage_skill).\n\nAddresses #1682\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-27T12:02:41Z",
          "tree_id": "e72cd37286c9d2be037f7470f9747aa4dc6869fe",
          "url": "https://github.com/endavis/infrafoundry/commit/320548690957dd05a72e7fba7db867a60a40a28a"
        },
        "date": 1795781025199,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 56.191376590394924,
            "unit": "iter/sec",
            "range": "stddev: 0.00015493308347733678",
            "extra": "mean: 17.796324999998934 msec\nrounds: 57"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10812.543818772852,
            "unit": "iter/sec",
            "range": "stddev: 0.000005656941803857316",
            "extra": "mean: 92.48517432722811 usec\nrounds: 11335"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "1f6274f5d0e329ff1c8d0b12592a6cbc419e287a",
          "message": "feat: renew acme certificates unattended (merges PR #1691, addresses #1682)\n\n- Add `foundry certs renew [NAME...] [--dry-run]` for timers and cron: it\n  processes certificates that are due, never issued, declared differently or\n  stored but not installed; it is silent and takes no lock when nothing is\n  due, and --dry-run takes no lock and contacts nothing. Exit codes 0/1/2/75.\n- Warn in `infra plan` about certificates that are due, expired, never issued\n  or not installed (offline, never raises).\n- Check in `infra doctor` that the Cloudflare token can read the zone, with\n  the token and zone id scrubbed from every message.\n- Emit CERTIFICATE_ISSUED, CERTIFICATE_INSTALLED and CERTIFICATE_FAILED\n  events; payloads carry no key material.\n- Document renewal, the systemd timer and cron examples, plan notes, the\n  doctor check and the events; update ADR-0040.\n\nAddresses #1682\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-27T12:55:26Z",
          "tree_id": "df6cc4c943a7e34a80155e4ed093d69d7c34c373",
          "url": "https://github.com/endavis/infrafoundry/commit/1f6274f5d0e329ff1c8d0b12592a6cbc419e287a"
        },
        "date": 1795784221800,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 65.89093638477449,
            "unit": "iter/sec",
            "range": "stddev: 0.0012026375535810609",
            "extra": "mean: 15.176594154929502 msec\nrounds: 71"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13060.50754591318,
            "unit": "iter/sec",
            "range": "stddev: 0.000008158556113697546",
            "extra": "mean: 76.56670282411147 usec\nrounds: 14022"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "415176393ae46ca2ed5d9f5d9bac16a81b7a3f5b",
          "message": "fix: check acme propagation at the zone's authoritative nameservers (merges PR #1693, addresses #1692)\n\nThe DNS-01 propagation check polled public DNS-over-HTTPS resolvers right\nafter creating the TXT record. A query that reached a resolver before the\nrecord was served cached the negative answer for the zone's SOA negative\nTTL, so every later poll within the timeout failed.\n\n- Query every authoritative nameserver of the zone directly (recursion off,\n  UDP with a TCP retry on truncation) with a small stdlib DNS client\n  (core/certs/dns_wire.py); all nameservers must serve every value.\n- Look the nameservers up with CloudflareDns.name_servers() (GET /zones/<id>).\n- Make DoH an opt-in later stage, off by default, polled only after the\n  authoritative stage passes.\n- Document the change, the zone-read token requirement and outbound DNS;\n  amend ADR-0040.\n\nAddresses #1692\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-27T13:16:35Z",
          "tree_id": "504d508b791ad5757da4c6b162f1eae9af638a4c",
          "url": "https://github.com/endavis/infrafoundry/commit/415176393ae46ca2ed5d9f5d9bac16a81b7a3f5b"
        },
        "date": 1795785482525,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 58.29306454805033,
            "unit": "iter/sec",
            "range": "stddev: 0.0005916041248105749",
            "extra": "mean: 17.1546994098365 msec\nrounds: 61"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 11209.383873032588,
            "unit": "iter/sec",
            "range": "stddev: 0.000012623755592440854",
            "extra": "mean: 89.21096924923671 usec\nrounds: 12455"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "583f041b7d574d259e4e8382df68c87caee6c05a",
          "message": "feat: install acme certificates on proxmox vms and oci instances (merges PR #1694, addresses #1682)\n\n- Accept Proxmox `vm` and OCI `instance` resources as certificate targets.\n  The endpoint comes from the resource's `ssh_host_key` block and its\n  package's `ssh_user` and `jumphost` variables; the VM's pinned host key\n  from the package secrets is required, and a target without one fails\n  before any ACME order.\n- Through a jumphost, use a nested strict ssh: the jump hop is checked\n  against the operator's known_hosts, the VM against its pinned key via a\n  0600 temporary file and HostKeyAlias. A direct target gets the pinned key\n  in a local 0600 file. Never StrictHostKeyChecking=no or accept-new;\n  certificate and key travel on stdin only.\n- Verify the served certificate through the jumphost with openssl when the\n  VM is behind one.\n- Add install_certificate to the Proxmox and OCI providers.\n- Document the targets in the acme, proxmox, oci and host-key-checking docs;\n  amend ADR-0040.\n- test_target_fields_are_validated used oci as its invalid-provider example;\n  it now uses opnsense, which is still not a target (approved).\n\nAddresses #1682\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-27T13:55:43Z",
          "tree_id": "cf1f248d8ea7108440c4c08608374ae6c4555d0e",
          "url": "https://github.com/endavis/infrafoundry/commit/583f041b7d574d259e4e8382df68c87caee6c05a"
        },
        "date": 1795787818550,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 46.78677777354004,
            "unit": "iter/sec",
            "range": "stddev: 0.0011599226321495823",
            "extra": "mean: 21.37355995833386 msec\nrounds: 48"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7683.5431928418475,
            "unit": "iter/sec",
            "range": "stddev: 0.000010888752431929918",
            "extra": "mean: 130.14828899922384 usec\nrounds: 8263"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "cd3e94922c86f77b280abeaeed279cd853770be3",
          "message": "feat: add a caddy reverse-proxy blueprint for device web uis (merges PR #1696, addresses #1689)\n\n- New `reverse-proxy` blueprint: one Proxmox VM (2 vCPU / 1 GB default,\n  fewer than 2 vCPUs rejected) running Caddy with automatic HTTPS off.\n- Routes are a blueprint input. One list renders the Caddyfile (validated\n  per route: label, backend URL, self-signed backends, Host handling,\n  source-network limits) and one Unbound host override per route, so the\n  two cannot drift; the override description carries the route summary so\n  `infra plan` shows route changes.\n- An after_apply handler renders the Caddyfile, connects over the pinned,\n  jumphost-aware SSH channel, runs `caddy validate`, and installs and\n  reloads only when the file changed.\n- An optional ACME certificate (#1682) in the same package targets the VM,\n  owned by caddy, and reloads Caddy on renewal.\n- Example package, guide (docs/guides/reverse-proxy.md), ADR-0041; split DNS\n  for tailnet clients is documented and tracked in #1695.\n\nAddresses #1689\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-27T15:37:38Z",
          "tree_id": "4f1e6e90b1644e386c0e3bf4f3433c8c496904fe",
          "url": "https://github.com/endavis/infrafoundry/commit/cd3e94922c86f77b280abeaeed279cd853770be3"
        },
        "date": 1795793920192,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 68.20944358781145,
            "unit": "iter/sec",
            "range": "stddev: 0.0007759548114876308",
            "extra": "mean: 14.660726541664578 msec\nrounds: 72"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12776.728438062886,
            "unit": "iter/sec",
            "range": "stddev: 0.000009376192837906955",
            "extra": "mean: 78.267297050857 usec\nrounds: 13937"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "c56a4f079047653a21c690ef8e268976e16c2c97",
          "message": "feat: manage tailnet split dns routes (merges PR #1701, addresses #1695)\n\n- Add a `dns_split_nameservers` tailscale resource type: one\n  `tailscale_dns_split_nameservers` per domain, alongside the existing\n  `dns_nameservers`, `dns_preferences` and `dns_search_paths` types.\n- Validate offline: domain syntax and length, IP-address nameservers\n  without duplicates, one route per domain (case-insensitive), and an\n  `import_id` equal to the domain so an existing route is adopted, not\n  replaced.\n- Keep `dns_configuration` unsupported. The provider's v0.29.3 docs list a\n  conflict only between it and the four granular DNS resources; correct\n  the old note that split nameservers conflicted with the other types\n  (provider reason string, docs, ADR-0020 amendment).\n- Document the type, the import of a route made in the admin console, and\n  link it from the reverse-proxy guide.\n- Two test_provider.py assertions that encoded the old exclusion are\n  updated (approved by the maintainer).\n\nAddresses #1695\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-27T16:27:56Z",
          "tree_id": "6adf907bdf5bc2d7deccb9d9cc40e088140111a5",
          "url": "https://github.com/endavis/infrafoundry/commit/c56a4f079047653a21c690ef8e268976e16c2c97"
        },
        "date": 1795796962286,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 46.30769907589206,
            "unit": "iter/sec",
            "range": "stddev: 0.0003707168611670799",
            "extra": "mean: 21.594681229165264 msec\nrounds: 48"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7715.114146428955,
            "unit": "iter/sec",
            "range": "stddev: 0.000020564296107048276",
            "extra": "mean: 129.61571028250611 usec\nrounds: 8315"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "cae7fdf9baf8f81016417495aeaedc5071a963c7",
          "message": "fix: default reverse-proxy disk_size to 32 GiB (merges PR #1702, addresses #1697)\n\nProxmox cannot shrink a cloned disk, so the 16 GiB default failed\nagainst the 32 GiB Ubuntu template and left the VM tainted. Raise the\ndefault to match the template and document the constraint. A test\nkeeps the default no smaller than the ubuntu-template blueprint's.\n\nAddresses #1697\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-27T16:47:32Z",
          "tree_id": "5c73c29adc48642e518e42e4f89122c99e1f9060",
          "url": "https://github.com/endavis/infrafoundry/commit/cae7fdf9baf8f81016417495aeaedc5071a963c7"
        },
        "date": 1795798129241,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 43.068086901340656,
            "unit": "iter/sec",
            "range": "stddev: 0.00032633812270679906",
            "extra": "mean: 23.21904853333226 msec\nrounds: 45"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7771.181838827978,
            "unit": "iter/sec",
            "range": "stddev: 0.000010175076532861718",
            "extra": "mean: 128.68055602605952 usec\nrounds: 8264"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "a00763cd4b59527d9e9ee76f2f2387ba7ace9fb3",
          "message": "fix: tag proxmox vms with their known ip addresses (merges PR #1704, addresses #1699)\n\n* fix: tag proxmox vms with their static ip addresses\n\nTags added by an external IP-tagging script showed up as drift on every\nplan. InfraFoundry now adds a regular VM's static IPv4 address (from its\nipconfig) to the generated tags, so the external script can be disabled\nand the plan shows no tag change. OVA and disk-image VMs, DHCP guests and\nIPv6 are not tagged. ip_tags: false opts a VM out.\n\nAddresses #1699\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* fix: tag dhcp-reserved proxmox vms with their known ip\n\nVMs whose address comes from a DHCP reservation render dhcp in their\nip_config but still have a known IPv4. Add an optional ip_addresses key\non regular VMs, validate it, and set it in the service-vm, reverse-proxy,\naiqum, console-connector and k3s-cluster blueprints so these VMs keep\ntheir IP tags once the external tagging script is off.\n\nAddresses #1699\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-27T16:56:50Z",
          "tree_id": "9ce3b28301160e3c7fd200a4caca4f283748269f",
          "url": "https://github.com/endavis/infrafoundry/commit/a00763cd4b59527d9e9ee76f2f2387ba7ace9fb3"
        },
        "date": 1795798692760,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 68.39655104622268,
            "unit": "iter/sec",
            "range": "stddev: 0.0003942015935512686",
            "extra": "mean: 14.620620260869522 msec\nrounds: 69"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13150.329896123414,
            "unit": "iter/sec",
            "range": "stddev: 0.0000049269862192476314",
            "extra": "mean: 76.04371965564073 usec\nrounds: 13940"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "cb9b315be8dd46c1dc9df183617db230c4de69aa",
          "message": "docs: document the reverse-proxy first-deployment order and agent requirement (merges PR #1706, addresses #1700)\n\ndocs: document reverse-proxy first-deployment order and ssh agent requirement\n\nGive the five-step first deployment, explain why the first certificate\nverify fails, record the decision not to avoid the extra round, and\ndocument the jump-host SSH agent requirement for applies and renewals.\n\nAddresses #1700\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-27T17:18:44Z",
          "tree_id": "b4d5cc297c824156cdc6faaa11b9eceba8fd767f",
          "url": "https://github.com/endavis/infrafoundry/commit/cb9b315be8dd46c1dc9df183617db230c4de69aa"
        },
        "date": 1795799990584,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 75.71292546766196,
            "unit": "iter/sec",
            "range": "stddev: 0.0003526375468776883",
            "extra": "mean: 13.207784454546191 msec\nrounds: 77"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 14054.611636371741,
            "unit": "iter/sec",
            "range": "stddev: 0.000004365306081400161",
            "extra": "mean: 71.15102329915068 usec\nrounds: 15580"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "0afc1725a4c0c9823346e6f5a99293f23e024e4f",
          "message": "fix: render proxmox vm ipconfig in a single ip_config block (merges PR #1707, addresses #1703)\n\nThe initialization block rendered ip_config twice. The second copy only\nhandled dhcp, so a static ipconfig combined with cloud_init_user_data\nproduced an empty ip_config, and tailscale_module_config alone produced\na second, empty ip_config block. Render one block whenever ipconfig is\nset, with both the dhcp and static branches.\n\nA DHCP ipconfig with tailscale_module_config and no cloud_init_user_data\nused to render two dhcp blocks and now renders one, which shows as a\nplan change on existing VMs of that shape.\n\nAddresses #1703\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-27T17:27:19Z",
          "tree_id": "00e93724a582a1f52298d5bbe5f0159bf55277f4",
          "url": "https://github.com/endavis/infrafoundry/commit/0afc1725a4c0c9823346e6f5a99293f23e024e4f"
        },
        "date": 1795800514754,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 85.59313707690478,
            "unit": "iter/sec",
            "range": "stddev: 0.00017934516999643763",
            "extra": "mean: 11.683179681818505 msec\nrounds: 88"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 15334.15769024659,
            "unit": "iter/sec",
            "range": "stddev: 0.000016014256608748183",
            "extra": "mean: 65.21388524888184 usec\nrounds: 16819"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "7ce9b488f5d0e67de7a5f4346e87cd764271a9a5",
          "message": "feat: install let's encrypt certificates on proxmox nodes (merges PR #1708, addresses #1705)\n\n* feat: install let's encrypt certificates on proxmox nodes\n\nAdd `kind: node` to the proxmox certificate target. The certificate is\ninstalled through the node API (POST /nodes/{node}/certificates/custom)\ninstead of SSH and verified with a TLS handshake on port 8006. Existing\nvm targets are unchanged. Documents the Sys.Modify permission and the\nmulti-node case.\n\nAddresses #1705\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* docs: use generic node names in proxmox node certificate examples and tests\n\nAddresses #1705\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* docs: use generic node names in proxmox node certificate tests\n\nAddresses #1705\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-27T19:14:16Z",
          "tree_id": "d87255b51cbb292d09b606d65d6c98a790031d96",
          "url": "https://github.com/endavis/infrafoundry/commit/7ce9b488f5d0e67de7a5f4346e87cd764271a9a5"
        },
        "date": 1795806932683,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 96.50261065053026,
            "unit": "iter/sec",
            "range": "stddev: 0.0005576260417158251",
            "extra": "mean: 10.362413962264194 msec\nrounds: 106"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 15640.004288583455,
            "unit": "iter/sec",
            "range": "stddev: 0.000005127976346332986",
            "extra": "mean: 63.93860139347647 usec\nrounds: 17654"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "f7a7d0b41a477142156a5a78c5474dd161273bf8",
          "message": "feat: bootstrap https on routeros devices with a self-signed certificate (merges PR #1711, addresses #1710)\n\nAdd a mikrotik `certificate` resource type that creates and signs a\nself-signed certificate, so ip.service can enable www-ssl and api-ssl\nbefore the first ACME certificate install. Signing is its own step, a\nsigned certificate is never patched, and three guards keep a switch\nfrom locking InfraFoundry out. The routeros-chr blueprint gains an\nopt-in https_bootstrap input, and the docs give the www -> https ->\nLet's Encrypt order.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-27T19:43:23Z",
          "tree_id": "b070d858ae4d8ac438c78f7ab3c360a1700fbe04",
          "url": "https://github.com/endavis/infrafoundry/commit/f7a7d0b41a477142156a5a78c5474dd161273bf8"
        },
        "date": 1795808685492,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 47.54147549521407,
            "unit": "iter/sec",
            "range": "stddev: 0.00014816703061294758",
            "extra": "mean: 21.034265124999507 msec\nrounds: 48"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7934.5021196291655,
            "unit": "iter/sec",
            "range": "stddev: 0.000009091477702200911",
            "extra": "mean: 126.03185239891738 usec\nrounds: 8462"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "73963141465583037cd6c70fdf9fc77b39b56f46",
          "message": "fix: add key-cert-sign so routeros can self-sign the bootstrap certificate (merges PR #1713, addresses #1712)\n\nRouterOS refuses /certificate sign with \"CA not found\" when the\ncertificate key-usage lacks key-cert-sign. Add it to the routeros-chr\nhttps bootstrap and the docs example, and reject a mikrotik certificate\nresource whose key-usage is set without it at validation time.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-27T20:05:16Z",
          "tree_id": "f42d75decc97a776304181a6d361e5788622be68",
          "url": "https://github.com/endavis/infrafoundry/commit/73963141465583037cd6c70fdf9fc77b39b56f46"
        },
        "date": 1795809995759,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 47.0948430674952,
            "unit": "iter/sec",
            "range": "stddev: 0.0003398213401238372",
            "extra": "mean: 21.23374736734602 msec\nrounds: 49"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7740.4201200226435,
            "unit": "iter/sec",
            "range": "stddev: 0.000013526719448092227",
            "extra": "mean: 129.19195398880683 usec\nrounds: 8411"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "ff9f8aea2a781164336a16cc8cb300aeffb067a2",
          "message": "feat: install let's encrypt certificates on mikrotik routeros devices (merges PR #1709, addresses #1683)\n\n* feat: install let's encrypt certificates on mikrotik routeros devices\n\nAdd the certificate install hook to the mikrotik provider: upload the PEM\nfiles over REST, import them, assign the certificate to api-ssl and\nwww-ssl, verify the served certificate, then remove the superseded\ninfrafoundry-installed one. Once a production certificate is installed\nfor a device, its REST client validates the CA chain and host name;\ndevices without a certificate target keep today's verify_ssl behaviour.\n\nAddresses #1683\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* fix: require tls 1.2 when checking a served mikrotik certificate chain\n\nAddresses #1683\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-27T20:18:00Z",
          "tree_id": "b1a41b0c319d1d6e0c4fa75bd81e01c8c71be0d5",
          "url": "https://github.com/endavis/infrafoundry/commit/ff9f8aea2a781164336a16cc8cb300aeffb067a2"
        },
        "date": 1795810776082,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 47.260107338230355,
            "unit": "iter/sec",
            "range": "stddev: 0.00021196611882457196",
            "extra": "mean: 21.159494895837128 msec\nrounds: 48"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7907.737945300918,
            "unit": "iter/sec",
            "range": "stddev: 0.000010131322553846403",
            "extra": "mean: 126.45841414032171 usec\nrounds: 8345"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "b02087745a941f5e0aa78317db0535eea58c12bf",
          "message": "feat: refuse moving routeros tls services off an installed certificate (merges PR #1715, addresses #1714)\n\nThe REST route from www to HTTPS (certificate create and sign, www-ssl and\napi-ssl, api_url switch, Let's Encrypt install) was verified live on a\nRouterOS 7.25.1 CHR with no code change.\n\nThe live run showed that the bootstrap's certificate pin on www-ssl and\napi-ssl fights the install: foundry certs issue names the certificate\ninfrafoundry-<target>-<sha prefix> and points both services at it, so the\nnext apply would move them back to the self-signed certificate while the\nclient validates the CA chain, locking InfraFoundry out.\n\nWhile the client validates, the plan now refuses an ip.service update that\nmoves www-ssl or api-ssl off an installed infrafoundry- certificate. The\ndocs say to drop certificate: from both services after the install, no\nlonger ask for a verify_ssl change, and mark the REST calls live-verified.\n\nAddresses #1714\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-27T20:40:02Z",
          "tree_id": "632df10c4c842c9c2dea4d003ec9a53fe8cc4aab",
          "url": "https://github.com/endavis/infrafoundry/commit/b02087745a941f5e0aa78317db0535eea58c12bf"
        },
        "date": 1795812076432,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 48.13639821343059,
            "unit": "iter/sec",
            "range": "stddev: 0.00017535452208338397",
            "extra": "mean: 20.77430046938969 msec\nrounds: 49"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7916.473142862532,
            "unit": "iter/sec",
            "range": "stddev: 0.000007892541872927739",
            "extra": "mean: 126.3188773528016 usec\nrounds: 8341"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "c6a206eb370c5b14f767a4713f17966a490c8900",
          "message": "fix: honour infrafoundry_output_dir everywhere and share generated with worktrees (merges PR #1717, addresses #1716)\n\nOne helper, infrafoundry.core.paths.output_root(), now decides the generated\nroot. It reads INFRAFOUNDRY_OUTPUT_DIR (unset, empty or whitespace means\n\"generated\"), expands ~ and makes the value absolute once. Every code path\nuses it:\n\n- the provider registrations in cli/main.py\n- the orchestrator, which now gets output_dir, and its default\n- infra security\n- state backup --include-generated\n- infra move-package\n- state rename-env\n\ninfra security, state backup and the orchestrator's default used to ignore\nthe variable.\n\ndoit worktree links each name in [tool.pyproject-template.worktree].shared\nfrom the new worktree to the main checkout. With shared = [\"generated\"], a\nworktree uses the main checkout's generated/ and its Terraform state, with\nno env var or direnv, so agent shells and uv run see it too. A name is\nlinked only when .gitignore ignores it, so the absolute link can never be\ncommitted; .gitignore gains /generated. Removing a merged worktree drops\nthe link and keeps its target, while a real generated/ directory still\nkeeps the worktree. The tools/doit change is recorded as a template\ndivergence.\n\nAlso fixes the infra security message that printed a literal {env}.\n\nAddresses #1716\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-27T21:08:19Z",
          "tree_id": "f592734b02f1013b62d37662868216a6195c2257",
          "url": "https://github.com/endavis/infrafoundry/commit/c6a206eb370c5b14f767a4713f17966a490c8900"
        },
        "date": 1795813758795,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 57.07348861523023,
            "unit": "iter/sec",
            "range": "stddev: 0.0006979412262730847",
            "extra": "mean: 17.521269932203637 msec\nrounds: 59"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10974.362028464197,
            "unit": "iter/sec",
            "range": "stddev: 0.0000057309671342345335",
            "extra": "mean: 91.12146996848661 usec\nrounds: 12054"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "e02d409dd90c7afd1a7c81084d8add2c12fd7873",
          "message": "feat: add a native ontap provider backed by pynetappfoundry (merges PR #1718, addresses #1373)\n\n* feat: add a native ontap provider backed by pynetappfoundry\n\nA first increment of native ONTAP management: data LIFs\n(network/ip/interfaces) over REST, with plan, apply, destroy and drift,\ninstead of the ontap-post-cluster Ansible role that only ran when the\ncluster was created.\n\n- providers/ontap: the provider, settings (secret:// credentials, TLS by\n  tls_fingerprint pin, CA bundle or an unsafe verify_ssl: false opt-out),\n  the network.ip.interface schema (svm, name, address, netmask,\n  home_node, home_port, service_policy or protocols, auto_revert, absent),\n  a read-first diff and manager, and a validator. Only svm-scope LIFs in\n  declared SVMs are considered; the LIF carrying the management address\n  is never changed or deleted.\n- providers/_netapp: the shared pynetappfoundry service layer for the\n  NetApp sibling providers. Credentials reach pynetappfoundry in memory\n  through a Config subclass; nothing is written to its config directory,\n  and the TLS pin is never persisted. pynetappfoundry is imported lazily,\n  so a core install without the extra fails with an install hint.\n- core/runners/ontap_rest_runner.py: the direct runner, registered with\n  the provider.\n- The netapp optional extra (infrafoundry[netapp]) carries\n  pynetappfoundry>=0.2.0, as the maintainer chose over the issue's\n  infrafoundry[ontap].\n- ADR-0042 records sibling providers over a shared service layer, the one\n  extra, in-memory credentials and TLS handling. docs/providers/ontap.md\n  documents settings, the spec download and the resource type.\n\nAddresses #1373\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* test: run the orchestrator default-root test in a clean cwd\n\ntest_init_with_defaults asserted Path.cwd() / \"generated\". Since the\ndefault root resolves symlinks, the test failed in every worktree made by\ndoit worktree, where generated links to the main checkout's directory. It\nnow chdirs into tmp_path, unsets INFRAFOUNDRY_OUTPUT_DIR and asserts\ntmp_path.resolve() / \"generated\". The behaviour under test is unchanged.\n\nAddresses #1373\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* test: parse the spec url host in the ontap validator test\n\nAddresses #1373\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* docs: record the live ontap provider run\n\nAddresses #1373\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-27T22:12:47Z",
          "tree_id": "7055676ff5b567b80def456a2010fac99bd74c8f",
          "url": "https://github.com/endavis/infrafoundry/commit/e02d409dd90c7afd1a7c81084d8add2c12fd7873"
        },
        "date": 1795817633158,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 55.289756040513495,
            "unit": "iter/sec",
            "range": "stddev: 0.0007713508060020074",
            "extra": "mean: 18.08653305084673 msec\nrounds: 59"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10718.186501167891,
            "unit": "iter/sec",
            "range": "stddev: 0.000009433588801037231",
            "extra": "mean: 93.2993655121635 usec\nrounds: 12213"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "fabdbd1f103a5b3dc6d56aad75c7bbce6af461e6",
          "message": "feat: install let's encrypt certificates on netapp ontap clusters (merges PR #1719, addresses #1684)\n\nImplement the certificate install hook for ONTAP cluster and SVM targets.\nThe installer posts the server certificate, key and intermediate chain to\n/api/security/certificates, binds it with PATCH /api/cluster/web or\n/api/svm/svms/{uuid}/web, verifies the served chain and deletes the\nsuperseded InfraFoundry-installed certificate. ONTAP 9.18 has no\n/api/security/ssl, so the binding uses the web service endpoints.\n\nServerNameAdapter and served_chain_validates move to shared core modules\nso the ONTAP client can switch from the fingerprint pin to CA validation\nonce a target carries a certificate, as the MikroTik client does.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-28T11:57:32Z",
          "tree_id": "fa9e0d42d58da0054e8c2c9c8c62ef1d0737e7a3",
          "url": "https://github.com/endavis/infrafoundry/commit/fabdbd1f103a5b3dc6d56aad75c7bbce6af461e6"
        },
        "date": 1795867136827,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 45.228874106298036,
            "unit": "iter/sec",
            "range": "stddev: 0.0014597623436529165",
            "extra": "mean: 22.109769914894958 msec\nrounds: 47"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7425.629789343625,
            "unit": "iter/sec",
            "range": "stddev: 0.000018047391209925313",
            "extra": "mean: 134.66871206467636 usec\nrounds: 8297"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "49b8dbe7a3023831efaad865646207c89bf8886e",
          "message": "fix: complete the ontap certificate chain with the cluster's trusted root (merges PR #1721, addresses #1720)\n\nONTAP verifies intermediate_certificates only within the request, so a\nLet's Encrypt chain that ends at a cross-signed certificate was refused\nwith \"unable to get issuer certificate\". Before the POST, the installer\nnow appends the self-signed server_ca certificate from the cluster's own\nstore that issued the top of the chain (subject match and a verifying\nsignature). When none matches, it fails before installing anything and\nnames the missing issuer; a staging certificate hits that error.\n\nLive-verified on an ONTAP 9.18.1 simulator: the production certificate\ninstalled, the served chain validates, and the client switched to CA\nvalidation.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-28T12:39:12Z",
          "tree_id": "c15c3d2a4db799d19a65466c23ac626a668546c8",
          "url": "https://github.com/endavis/infrafoundry/commit/49b8dbe7a3023831efaad865646207c89bf8886e"
        },
        "date": 1795869632675,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 46.98249254773017,
            "unit": "iter/sec",
            "range": "stddev: 0.00036039149120562104",
            "extra": "mean: 21.284524208333266 msec\nrounds: 48"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7936.661044412808,
            "unit": "iter/sec",
            "range": "stddev: 0.000010854692120000866",
            "extra": "mean: 125.99756930579422 usec\nrounds: 8412"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "c963823a989fa841e9d5864a823abaad3a1ff08d",
          "message": "fix: copy docs into the mutmut workspace so the stats run passes (merges PR #1723, addresses #1722)\n\nThe scheduled mutation run has checked no mutant since 2026-11-15. mutmut\nruns the selected tests inside mutants/, which held no docs/, and the\ndocs-example tests added since #804 read their examples from there. The\nfirst such read stopped pytest (-x) and with it the stats run.\n\nAddresses #1722.\n\n- Add docs/ to [tool.mutmut] also_copy, and docs to the data directories\n  tests/test_mutmut_project_paths.py checks, so a new docs read cannot\n  regress this unseen.\n- Deselect the OPNsense endpoint-literal guard in pytest_add_cli_args. It\n  parses the package source, which in mutants/ holds mutmut's generated\n  variants, so it was the next test to stop the stats run. A new test\n  keeps every deselected node id pointing at an existing test.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-29T11:59:42Z",
          "tree_id": "79fca13804173d99c578344a64b3b17db75ffaec",
          "url": "https://github.com/endavis/infrafoundry/commit/c963823a989fa841e9d5864a823abaad3a1ff08d"
        },
        "date": 1795953636763,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 78.51948982179394,
            "unit": "iter/sec",
            "range": "stddev: 0.0005428374890819461",
            "extra": "mean: 12.735691511363324 msec\nrounds: 88"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 15105.487132560766,
            "unit": "iter/sec",
            "range": "stddev: 0.0000030812104739052826",
            "extra": "mean: 66.20110898935799 usec\nrounds: 16286"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "e32ed9c211887d51408b9e67a4e79309970df1bb",
          "message": "feat: manage the gl.inet admin page host allowlist (merges PR #1725, addresses #1724)\n\n* feat: manage the gl.inet admin page host allowlist\n\nGL.iNet's web server serves its admin page only for the host names in\noui-httpd.main.allowed_host. Add a glinet.host_allowlist resource type to\nthe openwrt provider that declares that whole list for a device.\n\n- The list is staged with a uci set of the option, so it is replaced as a\n  whole and the section is never created, then applied and confirmed with\n  the provider's usual rollback.\n- A guard refuses a device without oui-httpd config, at plan time too.\n- The run's config list now adds the configs of its items, so a run\n  without the new type renders as before.\n- The plan lists the added and removed names.\n- Host names are validated: no scheme, port, path or whitespace.\n\nAddresses #1724.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* fix: use identifier-safe register names for uci configs with a hyphen\n\nAddresses #1724.\n\n* feat: write the gl.inet host allowlist with the plain uci cli\n\ncommunity.openwrt runs in ucode, which GL.iNet firmware on an OpenWrt\n21.02 base does not ship, so the allowlist could not run there.\n\n- glinet.host_allowlist now always takes its own raw uci block: a\n  section guard that tells a missing section apart from a uci that\n  cannot run, a pending-changes preflight, a read, a report task\n  carrying the diff, and delete/add_list/commit on apply. It has no ubus\n  rollback: the list cannot cut the management connection.\n- A run whose only UCI item is the allowlist renders no community.openwrt\n  task; runs without it render as before.\n- infra doctor gets the resources through a new additive\n  ValidatesConnectivityForResources protocol, and the openwrt validator\n  skips the ucode and ubus rollback checks for an allowlist-only device\n  and checks for oui-httpd.main instead.\n\nAddresses #1724.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* docs: record the live verification of the gl.inet host allowlist\n\nAddresses #1724.\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-29T14:19:04Z",
          "tree_id": "953c200715397723183619195eb99542e06f1044",
          "url": "https://github.com/endavis/infrafoundry/commit/e32ed9c211887d51408b9e67a4e79309970df1bb"
        },
        "date": 1795962020849,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 47.30864149530979,
            "unit": "iter/sec",
            "range": "stddev: 0.00012335682001905223",
            "extra": "mean: 21.13778727083382 msec\nrounds: 48"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7864.829042341931,
            "unit": "iter/sec",
            "range": "stddev: 0.00001009896251656271",
            "extra": "mean: 127.14834545243049 usec\nrounds: 8444"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "75e8346f29089f08df0e2cb7ab723ff17ac63f60",
          "message": "fix: keep host-name tls validation while a renewed certificate awaits install (merges PR #1728, addresses #1727)\n\nA reissued certificate is stored before it is installed, and the fresh\nentry reset installed_sha256 to \"\". Until the install finished, the\nMikroTik and ONTAP clients lost their host-name TLS validation and the\ninstall's own connection failed, although the device still served the\nprevious production certificate.\n\nA reissue now carries the install record of the entry it replaces:\ninstalled_sha256, installed_directory, installed_not_after and\ninstalled_names. An installed entry written before this change counts\nas describing itself. During the renewal window the entry counts as in\nservice when the installed and new certificates are both production,\nthe installed one has not expired, and it covers the target's server\nname. A production-to-staging reissue still falls back, before any\ndevice change. Status and the renewal plan keep reporting the new\ncertificate as not installed.\n\nAddresses #1727.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-29T19:55:25Z",
          "tree_id": "2bdbf497a0f7e4911c93fdecbc2a3dc79c5dab8d",
          "url": "https://github.com/endavis/infrafoundry/commit/75e8346f29089f08df0e2cb7ab723ff17ac63f60"
        },
        "date": 1795982213818,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 56.695687936053496,
            "unit": "iter/sec",
            "range": "stddev: 0.0007126212674480894",
            "extra": "mean: 17.638025684208827 msec\nrounds: 57"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10796.671755801273,
            "unit": "iter/sec",
            "range": "stddev: 0.0000054657289415706705",
            "extra": "mean: 92.62113571829944 usec\nrounds: 12327"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "8080b0203b5ebcbfc6d726c40a55fa43b9023fe7",
          "message": "feat: install let's encrypt certificates on gl.inet routers (merges PR #1726, addresses #1687)\n\n* feat: install let's encrypt certificates on gl.inet routers\n\nAdd an openwrt install target for GL.iNet routers through the\nInstallsCertificate hook (#1687). The pair goes in over SSH to the fixed\nnginx paths with the core SshCertificateInstaller, so neither ucode nor\nopenssl is needed on the router. The previous pair is backed up and\nrestored when the served certificate does not match or the RPC client\ncannot validate it.\n\nA new ChecksServedCertificate protocol lets certs renew (not --dry-run)\nand certs issue detect a router that serves another certificate, for\nexample after a firmware upgrade, and reinstall it without a new order.\ninfra plan warns about it. The GL.iNet RPC client switches from the\nfingerprint pin to CA and host-name validation once a production\ncertificate is installed on the device.\n\nDocs, ADR-0040 and ADR-0036 are updated. Addresses #1687.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* test: assert the gl.inet validation hint with a regex match\n\nAddresses #1687.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* fix: reload gl.inet nginx with a signal to the running master\n\nThe GL.iNet init script defines no reload_service, and procd restarts\nthe nginx instance only when nginx.conf itself changed, so\n/etc/init.d/nginx reload left the old pair loaded and the served check\nrestored the previous certificate. nginx -s reload signals the master\nthrough its pid file. Found in the live test.\n\nAddresses #1687.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-29T20:11:31Z",
          "tree_id": "2b15a404cfb62326fcb245a32007e400e474de45",
          "url": "https://github.com/endavis/infrafoundry/commit/8080b0203b5ebcbfc6d726c40a55fa43b9023fe7"
        },
        "date": 1795983168069,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 47.659987264416124,
            "unit": "iter/sec",
            "range": "stddev: 0.00010170544589010417",
            "extra": "mean: 20.98196112500054 msec\nrounds: 48"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7248.673687415437,
            "unit": "iter/sec",
            "range": "stddev: 0.000024528798939283027",
            "extra": "mean: 137.95627215722504 usec\nrounds: 8451"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "82c76330b27175638db343c03326e009c0226e29",
          "message": "feat: install let's encrypt certificates on openmediavault (merges PR #1730, addresses #1729)\n\n* feat: install let's encrypt certificates on openmediavault\n\nAdd a certificate-only omv provider. It installs an ACME certificate\nthrough OMV's web UI JSON-RPC endpoint with a cookie session:\nCertificateMgmt.set stores the full chain and the key under a fixed\nInfraFoundry comment (a renewal updates the same object),\nWebGui.setSettings enables SSL and points it at the certificate while\nkeeping the port and timeout settings, Config.applyChanges deploys the\nchange, and the served certificate is verified, reconnecting after the\nnginx restart.\n\nThe key goes only in the request body and is scrubbed from every\nmessage; the RPC error trace is never surfaced. A plain-HTTP api_url\nmust be allowed explicitly with allow_http for the first install. Once\na production certificate is installed the client uses HTTPS with CA\nand host-name validation. serves_certificate lets certs renew reinstall\na replaced certificate.\n\nDocs, mkdocs nav and ADR-0040 are updated. Addresses #1729.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* fix: create a new omv certificate object on every install\n\nOMV restarts nginx only when the web UI's site file changes, and the\nsite file names the certificate by uuid. An in-place update of the same\nobject wrote the new file to disk but nginx kept serving the old one,\nso a renewal failed its served check. Found in the live test.\n\nEvery install now creates a new marked object, points the web UI at it\n(the site file changes and nginx restarts), verifies the served\ncertificate, and only then deletes the previous marked objects and\napplies again. A failed delete only warns; a failed check deletes\nnothing.\n\nAddresses #1729.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-30T10:06:36Z",
          "tree_id": "e1aa434295cdf177cb1b825c3158295732a62d76",
          "url": "https://github.com/endavis/infrafoundry/commit/82c76330b27175638db343c03326e009c0226e29"
        },
        "date": 1796033245709,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 47.81618020768669,
            "unit": "iter/sec",
            "range": "stddev: 0.00036227352406346366",
            "extra": "mean: 20.91342293877429 msec\nrounds: 49"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7891.211637423892,
            "unit": "iter/sec",
            "range": "stddev: 0.000012234081077096268",
            "extra": "mean: 126.72325188409884 usec\nrounds: 8492"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "49699333+dependabot[bot]@users.noreply.github.com",
            "name": "dependabot[bot]",
            "username": "dependabot[bot]"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "dd8108b48c0a2ff3483150d287b5f212f793c088",
          "message": "chore(deps): Bump ansible from 14.6.0 to 15.0.0 (merges PR #1733)\n\nBumps [ansible](https://github.com/ansible-community/ansible-build-data) from 14.6.0 to 15.0.0.\n- [Changelog](https://github.com/ansible-community/ansible-build-data/blob/main/docs/release-process.md)\n- [Commits](https://github.com/ansible-community/ansible-build-data/compare/14.6.0...15.0.0)\n\n---\nupdated-dependencies:\n- dependency-name: ansible\n  dependency-version: 15.0.0\n  dependency-type: direct:production\n  update-type: version-update:semver-major\n...\n\nSigned-off-by: dependabot[bot] <support@github.com>\nCo-authored-by: dependabot[bot] <49699333+dependabot[bot]@users.noreply.github.com>",
          "timestamp": "2026-11-30T10:26:10Z",
          "tree_id": "7620879f02824e89782a0178a159b72ab75b6023",
          "url": "https://github.com/endavis/infrafoundry/commit/dd8108b48c0a2ff3483150d287b5f212f793c088"
        },
        "date": 1796034831662,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 99.0411867981999,
            "unit": "iter/sec",
            "range": "stddev: 0.00032774687550397565",
            "extra": "mean: 10.09680954285753 msec\nrounds: 105"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 15486.953802811962,
            "unit": "iter/sec",
            "range": "stddev: 0.000013878486271551302",
            "extra": "mean: 64.57047736646766 usec\nrounds: 17209"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "49699333+dependabot[bot]@users.noreply.github.com",
            "name": "dependabot[bot]",
            "username": "dependabot[bot]"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "6b54cc7d64f47e77d210be512da252724c0e0acf",
          "message": "chore(deps): Bump cyclonedx-bom from 8.0.1 to 9.0.0 (merges PR #1735)\n\nBumps [cyclonedx-bom](https://github.com/CycloneDX/cyclonedx-python) from 8.0.1 to 9.0.0.\n- [Release notes](https://github.com/CycloneDX/cyclonedx-python/releases)\n- [Changelog](https://github.com/CycloneDX/cyclonedx-python/blob/main/CHANGELOG.md)\n- [Commits](https://github.com/CycloneDX/cyclonedx-python/compare/v8.0.1...v9.0.0)\n\n---\nupdated-dependencies:\n- dependency-name: cyclonedx-bom\n  dependency-version: 9.0.0\n  dependency-type: direct:production\n  update-type: version-update:semver-major\n...\n\nSigned-off-by: dependabot[bot] <support@github.com>\nCo-authored-by: dependabot[bot] <49699333+dependabot[bot]@users.noreply.github.com>",
          "timestamp": "2026-11-30T10:43:21Z",
          "tree_id": "a58a96d99d2a3d1ad6a295bf36121cb172f6712c",
          "url": "https://github.com/endavis/infrafoundry/commit/6b54cc7d64f47e77d210be512da252724c0e0acf"
        },
        "date": 1796035718270,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 57.182393838681676,
            "unit": "iter/sec",
            "range": "stddev: 0.00045159893623207363",
            "extra": "mean: 17.48790025862014 msec\nrounds: 58"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10662.50147309688,
            "unit": "iter/sec",
            "range": "stddev: 0.000005968158212669664",
            "extra": "mean: 93.78662244719523 usec\nrounds: 11262"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "3cbdc83b235917b881d379ba44fa228d510084a8",
          "message": "chore: synchronize with pyproject-template c414996 (merges PR #1737, addresses #1736)\n\nSyncs pyproject-template from ef82475 to c414996. Takes the following\ntemplate improvements:\n- endavis/pyproject-template#1254 (template update check no longer caches the head)\n- endavis/pyproject-template#1262 (CI jobs run on the Python setup-python installs)\n- endavis/pyproject-template#1263 (doit adr nav entries placed beside their series)\n- endavis/pyproject-template#1264 (coverage in its own CI job)\n- endavis/pyproject-template#1267 (setup-uv built-in cache)\n- endavis/pyproject-template#1271, #1276, #1279 (documented-path and doc scan fixes)\n- endavis/pyproject-template#1273, #1277, #1304 (mutmut config checks)\n- endavis/pyproject-template#1281, #1310, #1312, #1320 (dangerous-command hook fixes)\n- endavis/pyproject-template#1286 (portable-tests rule)\n- endavis/pyproject-template#1289, #1295, #1298, #1300, #1303 (doit tooling fixes)\n- endavis/pyproject-template#1290 (.gitattributes with LF)\n- endavis/pyproject-template#1294 (test git fixtures isolated from global config)\n- endavis/pyproject-template#1322, #1324 (faster test fixtures, hook_loader)\n- endavis/pyproject-template#1328 (implement-issue branch-update procedure)\n- endavis/pyproject-template#1331, #1332 (CI timeouts, JUnit, ci-triage, doit ci_timings)\n- endavis/pyproject-template#1338 (Dependabot schedule)\n- endavis/pyproject-template#1345, #1346, #1350 (xdist worker sizing, ADR-9032)\n- endavis/pyproject-template#1347 (template-sync dependency-bump guidance)\n- endavis/pyproject-template#1348, #1349 (ci_timings and coverage job fixes)\n- dependency floor bumps; uv.lock moves no package\n\nCI stays Linux-only (ADR-0001): no OS matrix, all_os input or Windows\ndoit steps, and their tests are left out. Bare test-helper imports are\nrewritten to tests.* because tests/ is a package here\n(endavis/pyproject-template#1351). Each local deviation is recorded in\ndocs/development/pyproject-template-divergences.md.\n\nAddresses #1736\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1seJg9hP5oAAH8MdRKN\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-11-30T17:06:31Z",
          "tree_id": "99a964bf05a7d4d2c54e8b7a34f243682db8dda7",
          "url": "https://github.com/endavis/infrafoundry/commit/3cbdc83b235917b881d379ba44fa228d510084a8"
        },
        "date": 1796058444224,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 67.12009807806635,
            "unit": "iter/sec",
            "range": "stddev: 0.00018021250748550253",
            "extra": "mean: 14.898667144927522 msec\nrounds: 69"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10763.930228198778,
            "unit": "iter/sec",
            "range": "stddev: 0.0000064367164637296704",
            "extra": "mean: 92.90286900785111 usec\nrounds: 11390"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "1fc2b49dfcda500fd7f68c4594dde4724a25c193",
          "message": "feat: verify reverse-proxy backends against a trusted ca (merges PR #1738, addresses #1698)\n\n* feat: verify reverse-proxy backends against a trusted ca\n\nAdd per-route trusted_ca (a PEM file kept with the package) and\ntls_server_name to the reverse-proxy blueprint. Caddy verifies the\nbackend certificate against the CA instead of skipping verification.\ntrusted_ca and insecure are mutually exclusive; both need an https\nbackend.\n\nThe CA is installed on the proxy VM next to the proxy certificate,\nroot-owned and readable by Caddy, before caddy validate. Caddy reloads\nonly when the Caddyfile or a CA changed; a failed validate restores the\nprevious CA files and stale CA files are removed after a reload.\n\nAddresses #1698\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* fix: pass the backend ca files through a directory instead of stdout\n\nThe renderer wrote the CA payload to stdout, which CodeQL reports as\nclear-text logging of sensitive data. --cas-dir now writes each CA to\na file in a private temporary directory and the config script builds\nthe same RP_CAS payload from those files; the node script and the\npayload format are unchanged.\n\nAddresses #1698.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-02T09:28:16Z",
          "tree_id": "6774518d4f4db7c6baac76b6b95cfe0718351825",
          "url": "https://github.com/endavis/infrafoundry/commit/1fc2b49dfcda500fd7f68c4594dde4724a25c193"
        },
        "date": 1796203746887,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 46.37127909308883,
            "unit": "iter/sec",
            "range": "stddev: 0.0004090331023273948",
            "extra": "mean: 21.56507259574472 msec\nrounds: 47"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6255.561093190153,
            "unit": "iter/sec",
            "range": "stddev: 0.000010405502228686933",
            "extra": "mean: 159.8577625736254 usec\nrounds: 6621"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "7ba08051e54a132438f3303bd3fa1efba6c4f6c0",
          "message": "feat: print stage progress in the firmware upgrade commands (merges PR #1739, addresses #1681)\n\nThe mikrotik, openwrt and qnap upgrade commands now print a timestamped\nline at every stage boundary (install requested, device down, back up,\nversion confirmed, re-plan started) through a progress callback the\nupgraders accept, so an interrupted run shows the last completed stage.\nThe upgraders stay free of click; the CLI passes a printer and the tests\npass a recorder. Output only: behaviour is otherwise unchanged.\n\nAddresses #1681\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-02T09:44:07Z",
          "tree_id": "6973c50df3e93c3359f7d00a65ffb4362b4c00a5",
          "url": "https://github.com/endavis/infrafoundry/commit/7ba08051e54a132438f3303bd3fa1efba6c4f6c0"
        },
        "date": 1796204695785,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 65.21949047193543,
            "unit": "iter/sec",
            "range": "stddev: 0.0020648202454465843",
            "extra": "mean: 15.332839811594505 msec\nrounds: 69"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10457.410482135461,
            "unit": "iter/sec",
            "range": "stddev: 0.000006367134286235295",
            "extra": "mean: 95.6259679878029 usec\nrounds: 11152"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "75107c0a93a6c9f884b825fd5888946230b63256",
          "message": "fix: apply bare fields on resources-dir entries instead of dropping them (merges PR #1740, addresses #1680)\n\nResourceCentricLoader read only item.get(\"config\", {}), so fields set\ndirectly on a resource entry were silently dropped and the resource\nplanned with defaults. An entry without config: now takes every key\nexcept name, provider, type, import_id, events and the instance\nselector keys as its config, as the package loader does. An entry that\nmixes config: with other keys is rejected, naming the stray keys.\n\nBehaviour change: entries that carry bare fields today start applying\nthem; run infra plan once per environment after upgrading.\n\nAddresses #1680.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-02T09:58:24Z",
          "tree_id": "988cd694b8c296319395a85aaea90d36da091c94",
          "url": "https://github.com/endavis/infrafoundry/commit/75107c0a93a6c9f884b825fd5888946230b63256"
        },
        "date": 1796205550826,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 81.2221109966569,
            "unit": "iter/sec",
            "range": "stddev: 0.0002413066570175311",
            "extra": "mean: 12.311918364706871 msec\nrounds: 85"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 11356.828087839245,
            "unit": "iter/sec",
            "range": "stddev: 0.000008183256318751603",
            "extra": "mean: 88.0527548947217 usec\nrounds: 12207"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "2f205dc24776d28b533cfa29a56dd549dd81338a",
          "message": "feat: add a native aiqum provider for cluster data sources (merges PR #1741, addresses #1378)\n\n* feat: add a native aiqum provider for cluster data sources\n\nAdds an aiqum provider (ADR-0042) over pynetappfoundry's AIQUM client with\none resource type, admin.datasources.cluster: plan shows a data source to\nadd or remove, apply converges, a second apply is a no-op, and destroy\nremoves it and waits for AIQUM to finish. Credentials come from\nprovider_settings.aiqum secret refs and package secret refs and are kept\nout of logs, errors, repr and state rows.\n\nA runner can now report deferred_resources: resources whose prerequisite\nis not ready yet. The deployment executor gives the reporting runner one\nadd-only retry after the package on_create event, so an ontap-cluster's\nfirst deploy registers it in AIQUM within the same apply (ADR-0043).\n\nThe ontap-cluster blueprint declares its data source as an aiqum resource\n(aiqum_register) and ontap-aiqum-register.py is removed, destroy included.\n\nAddresses #1378\n\nBREAKING CHANGE: ontap-cluster's aiqum_address, aiqum_admin_user,\naiqum_admin_password, aiqum_ca_cert and aiqum_tls_insecure inputs are\nremoved. Configure the AIQUM connection in provider_settings.aiqum and set\naiqum_register: \"true\" on the package; a package that still sets\naiqum_address fails to load with a migration message.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* docs: record the aiqum provider live test results\n\nAddresses #1378\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* fix: keep secret references out of the resolver debug log\n\nThe debug line after a resolve logged the full secret:// reference. Log the\nbackend name only.\n\nAddresses #1378\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* fix: drop the resolver debug line derived from the secret reference\n\nCodeQL also flags the backend name, since it is parsed from the reference.\nThe line carried no information worth the risk, so remove it.\n\nAddresses #1378\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-02T17:44:24Z",
          "tree_id": "5f312728aec7c7f24b3b1cfedff27c2c7348e5af",
          "url": "https://github.com/endavis/infrafoundry/commit/2f205dc24776d28b533cfa29a56dd549dd81338a"
        },
        "date": 1796233885615,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 45.30565071190989,
            "unit": "iter/sec",
            "range": "stddev: 0.0004539061632996148",
            "extra": "mean: 22.072301893616135 msec\nrounds: 47"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 5919.335202598499,
            "unit": "iter/sec",
            "range": "stddev: 0.000025047938903313847",
            "extra": "mean: 168.93789011323688 usec\nrounds: 6625"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "707b2a6d03b51a3346233fae9bbcd58aeec53dd4",
          "message": "feat: pin the tailscale version of gl.inet routers (merges PR #1743, addresses #1742)\n\n* feat: pin the tailscale version of gl.inet routers\n\nAdds a glinet.tailscale resource to the openwrt provider with a required\nversion (and an optional sha256 pin). Plan reads the installed version over\nSSH and shows the change; apply installs the matching tiny build of the\nglinet-tailscale-updater project after verifying its checksum against the\nrelease's checksums.txt, the GitHub asset digest and the declared sha256,\nthen swaps it in atomically, restarts Tailscale and verifies the version,\nrolling back on any failure. Node state and identity are never touched.\nDrift and plan show a firmware upgrade that restores the bundled build.\n\nADR-0044 records the build source and trust decision.\n\nAddresses #1742\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* fix: start the gl.inet tailscale install without nohup\n\nGL.iNet busybox has no nohup, so the detached install script never ran and\nthe host waited out its deadline on a status the launcher had written. Detach\nwith a subshell that ignores SIGHUP and SIGPIPE, have the script write its own\nfirst status, and report a launch that never started (with the install log\ntail) after a short grace period. Records the live test in the provider docs.\n\nAddresses #1742\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-04T07:54:02Z",
          "tree_id": "5162b5f4846b49b732bc6f37a3d70e3a4e05af61",
          "url": "https://github.com/endavis/infrafoundry/commit/707b2a6d03b51a3346233fae9bbcd58aeec53dd4"
        },
        "date": 1796370881703,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 82.96919916946604,
            "unit": "iter/sec",
            "range": "stddev: 0.0008028292352623397",
            "extra": "mean: 12.052665447059246 msec\nrounds: 85"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13064.712372436445,
            "unit": "iter/sec",
            "range": "stddev: 0.000005833829214214254",
            "extra": "mean: 76.54206013059816 usec\nrounds: 14086"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "a58366f9ce34d82eb14d0590c114205a2e719f6d",
          "message": "docs: record that the gl.inet tailscale build survived a firmware upgrade (merges PR #1745, addresses #1744)\n\nA GL.iNet router running a 1.106.3 tiny build installed by\nglinet.tailscale kept that build across a firmware upgrade from 4.11.0\nto 4.11.3, and the next plan showed it up to date. Record the result,\nits one-upgrade caveat, and the SSH host-key change the upgrade caused.\n\nAddresses #1744\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-04T14:22:00Z",
          "tree_id": "bd1ecc7b8417dbee68b6564eca850fb24b67b0ee",
          "url": "https://github.com/endavis/infrafoundry/commit/a58366f9ce34d82eb14d0590c114205a2e719f6d"
        },
        "date": 1796394174691,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 45.383068214210816,
            "unit": "iter/sec",
            "range": "stddev: 0.0023964944156198947",
            "extra": "mean: 22.034649470589777 msec\nrounds: 51"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6245.9353765504175,
            "unit": "iter/sec",
            "range": "stddev: 0.00001085955852360353",
            "extra": "mean: 160.10412207503379 usec\nrounds: 7094"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "ac792b7f87ddb1ab75148aa88211f4e2184a3a75",
          "message": "feat: manage tailscale ssh on gl.inet routers (merges PR #1747, addresses #1746)\n\nAdd an optional boolean `ssh` field to the glinet.tailscale resource.\nPlan reads RunSSH from `tailscale debug prefs` and reports a change only\nwhen it differs; apply runs `tailscale set --ssh=<bool>` and reads the\nvalue back, failing when it did not take effect.\n\n`version` is now optional so Tailscale SSH can be managed without\nswapping the vendor build; at least one of `version` or `ssh` is\nrequired, and `sha256` requires `version`.\n\nTurning SSH off on a router whose settings address is a tailnet address\ncuts the management connection, so plan and apply refuse it before any\nwrite unless `confirm_management_change: true` is set. With the flag,\nthe change over the tailnet is launched detached and not read back.\n\nAddresses #1746\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-04T20:51:29Z",
          "tree_id": "74c5ba85092824e66c704387a0b22d052eecf25f",
          "url": "https://github.com/endavis/infrafoundry/commit/ac792b7f87ddb1ab75148aa88211f4e2184a3a75"
        },
        "date": 1796417548917,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 83.27037619393778,
            "unit": "iter/sec",
            "range": "stddev: 0.0005805418940354329",
            "extra": "mean: 12.00907268235449 msec\nrounds: 85"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12246.889072568323,
            "unit": "iter/sec",
            "range": "stddev: 0.000011665046064447513",
            "extra": "mean: 81.65338920558115 usec\nrounds: 13859"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "7b77de4819c9c871bb3f1cc188594ba32c75885a",
          "message": "docs: record how tailscale ssh survives gl.inet's tailscale restart (merges PR #1748, addresses #1746)\n\nReplace the \"not checked live\" note with the live result: GL's ifup\nhotplug restart runs `tailscale up --reset` without `--ssh` and turns\nTailscale SSH off; the gl-tailscale-fix add-on's own hook turns it back\non. Note that a version install also turns SSH off and apply re-sets it.\n\nAddresses #1746\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-05T12:28:32Z",
          "tree_id": "86f26824378a242f0d6338e5f526ac1c26481093",
          "url": "https://github.com/endavis/infrafoundry/commit/7b77de4819c9c871bb3f1cc188594ba32c75885a"
        },
        "date": 1796473762163,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 43.52409106461074,
            "unit": "iter/sec",
            "range": "stddev: 0.00045433469840748644",
            "extra": "mean: 22.975781355560482 msec\nrounds: 45"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6195.212851181333,
            "unit": "iter/sec",
            "range": "stddev: 0.000011445459391288693",
            "extra": "mean: 161.4149544207049 usec\nrounds: 6560"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "2e2996edb3f4b74e2323f6396c8614398bf95e91",
          "message": "feat: restore restic backups of kubernetes workloads (merges PR #1752, addresses #1749)\n\nAdd `foundry provider kubernetes restore`, which restores a restic\nsnapshot into a workload's volume from a `restore:` block declared on\nthe backup `cronjobs` resource. The restore reuses the backup\ncontainer's image and env, so the repository credentials are declared\nonce.\n\nThe command lists snapshots with a short read-only Job in the cluster,\nselects `latest` or a given id, confirms, then suspends the backup\nCronJob, scales the workload to 0, empties the target and runs\n`restic restore` in a one-off Job with the claim mounted read-write,\noptionally chowns, scales the workload back up and resumes the\nCronJob. A failure leaves the workload scaled down and the CronJob\nsuspended, and reports the step and the Job's log tail. `--dry-run`\nruns only the listing Job. The run holds the environment lock.\n\nCluster access reuses the existing requests-based API connection; no\nnew dependency. The restore block is validated offline. ADR-0045\nrecords the design.\n\nAddresses #1749\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-05T13:10:50Z",
          "tree_id": "18350e59b5322b134a74d466573f497d8b055fd5",
          "url": "https://github.com/endavis/infrafoundry/commit/2e2996edb3f4b74e2323f6396c8614398bf95e91"
        },
        "date": 1796476292235,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 63.88850286896199,
            "unit": "iter/sec",
            "range": "stddev: 0.0006056186165053462",
            "extra": "mean: 15.652268484848394 msec\nrounds: 66"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9911.396694149043,
            "unit": "iter/sec",
            "range": "stddev: 0.00001451294830563741",
            "extra": "mean: 100.89395378456864 usec\nrounds: 10992"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "4aa04e421c0c61e2aaf648bebb2ebe5cac29eabf",
          "message": "feat: skip unreachable transient devices instead of aborting the run (merges PR #1761, addresses #1753)\n\nAdd an opt-in transient setting on openwrt device instances. A TCP probe\nbefore plan, apply, drift detect and openwrt upgrade skips an offline\ntransient instance with a warning and summary line; --strict makes it an\nerror. Host-key, authentication and other failures still fail the run, and\nskipped instances are recorded as not checked, never in sync.\n\nAddresses #1753\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-05T13:38:35Z",
          "tree_id": "ba8495ac6a7bd1840359e0517f6200033f687883",
          "url": "https://github.com/endavis/infrafoundry/commit/4aa04e421c0c61e2aaf648bebb2ebe5cac29eabf"
        },
        "date": 1796477953894,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 93.66326193622555,
            "unit": "iter/sec",
            "range": "stddev: 0.0007489251721908438",
            "extra": "mean: 10.676544669999757 msec\nrounds: 100"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13102.582098203953,
            "unit": "iter/sec",
            "range": "stddev: 0.000004868556227477554",
            "extra": "mean: 76.32083451223525 usec\nrounds: 14279"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "d892742ae426cdd9864920d4f235ac11fa540759",
          "message": "feat: target a single device in infra plan and apply (merges PR #1764, addresses #1754)\n\n* feat: target a single device in infra plan and apply\n\nAdd a repeatable --device option to infra plan, apply, destroy and doctor,\nand to infra drift detect. It selects exact openwrt device instances (the\nprimary by its name too), fails before any run on an undeclared name, and is\nmutually exclusive with --package and --resource like --cluster and --firewall.\n\nAddresses #1754\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* test: cover device targeting together with transient devices\n\nCover --device with --strict and --device selecting an offline transient\ndevice in plan and drift detect.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-05T13:52:42Z",
          "tree_id": "16343d265de63cc36309a77a322a23d64b599673",
          "url": "https://github.com/endavis/infrafoundry/commit/d892742ae426cdd9864920d4f235ac11fa540759"
        },
        "date": 1796478808781,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 45.92105725312071,
            "unit": "iter/sec",
            "range": "stddev: 0.0005581991625103915",
            "extra": "mean: 21.7765021063848 msec\nrounds: 47"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6153.457577067887,
            "unit": "iter/sec",
            "range": "stddev: 0.000013256365670067624",
            "extra": "mean: 162.51026150350066 usec\nrounds: 6585"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "6c49c1523d34a0c01625df7cfa6fd3b955ee39d2",
          "message": "fix: persist tailscale IP forwarding across reboots (merges PR #1766, addresses #1765)\n\nThe pinned tailscale cloud-init module enables forwarding with a\nruntime-only sysctl -w, so an exit node or subnet router stopped\nforwarding after its first reboot. When advertise_exit_node or\nadvertise_routes is set, append a first-boot shell-script part that\nwrites /etc/sysctl.d/99-tailscale.conf and applies it. A shell script\navoids clashing with user cloud-config parts, which cloud-init merges by\nreplacing top-level keys. The host provider now checks only the\nuser-supplied additional_parts, so hosts with advertise_routes still\nvalidate.\n\nAddresses #1765\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1scUm5C9UmDFrCFAJjY\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-05T21:01:28Z",
          "tree_id": "b2b1c120dd2ce4115c559fa96285bb6e516eb407",
          "url": "https://github.com/endavis/infrafoundry/commit/6c49c1523d34a0c01625df7cfa6fd3b955ee39d2"
        },
        "date": 1796504531482,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 86.15513494915035,
            "unit": "iter/sec",
            "range": "stddev: 0.0005811726211566772",
            "extra": "mean: 11.606969225806566 msec\nrounds: 93"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12946.80732179859,
            "unit": "iter/sec",
            "range": "stddev: 0.000006140777969939304",
            "extra": "mean: 77.23911966437441 usec\nrounds: 13705"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "6775876733462efae9f8c1cbf2746d4b78179300",
          "message": "chore: bump filelock to 4.3.3 for pip-audit advisories (merges PR #1770, addresses #1769)\n\npip-audit fails on filelock 4.2.4, a transitive dev dependency (via\npre-commit/virtualenv and pip-audit's cachecontrol), for advisories\nfixed in 4.3.0. Upgrade it in uv.lock only.\n\nAddresses #1769\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1scUm5C9UmDFrCFAJjY\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-05T21:32:49Z",
          "tree_id": "8cb4ef98206dba13aa1667e41db2a9a3e9fa4086",
          "url": "https://github.com/endavis/infrafoundry/commit/6775876733462efae9f8c1cbf2746d4b78179300"
        },
        "date": 1796506419710,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 43.721466872780354,
            "unit": "iter/sec",
            "range": "stddev: 0.00024193471907203566",
            "extra": "mean: 22.87205968888865 msec\nrounds: 45"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6104.876574006877,
            "unit": "iter/sec",
            "range": "stddev: 0.000014949625945137348",
            "extra": "mean: 163.8034754474421 usec\nrounds: 6537"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "32e12437279faad5b2c150a0669293b79140d8ea",
          "message": "fix: stop upstream image refreshes from replacing proxmox templates (merges PR #1768, addresses #1767)\n\nThe download_image resource left bpg's overwrite at its default (true),\nwhich compares the stored file size with the URL's Content-Length on\nevery refresh. A publisher re-publishing an image at the same URL then\nreplaced the download, the build marker and the template, and the\ntemplate's prevent_destroy failed every plan that included it,\nincluding plans for VM packages that only clone it. Render\noverwrite = false, so the template changes only when the configured\nurl, filename, decompression or customize changes.\n\nAddresses #1767\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1scUm5C9UmDFrCFAJjY\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-05T21:38:10Z",
          "tree_id": "6a16934f3d4c4e707d46260a48733fecfb6373a1",
          "url": "https://github.com/endavis/infrafoundry/commit/32e12437279faad5b2c150a0669293b79140d8ea"
        },
        "date": 1796506733455,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 63.03553690332013,
            "unit": "iter/sec",
            "range": "stddev: 0.0011746018089780767",
            "extra": "mean: 15.864067304348275 msec\nrounds: 69"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10536.550753501766,
            "unit": "iter/sec",
            "range": "stddev: 0.000006680421116894864",
            "extra": "mean: 94.90771917628314 usec\nrounds: 11363"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "8164150bd51707134ec036b49bd566be042b41aa",
          "message": "fix: remove the old tailnet device when apply replaces an instance (merges PR #1772, addresses #1771)\n\nTailnet device removal (#1401) ran only after infra destroy. When infra\napply replaced an instance with a tailscale block, the old device stayed,\nthe replacement joined under a suffixed name (<hostname>-1), and\nhostname-based route approval could hit the stale device.\n\nThe terraform runner now reports the addresses a plan deletes or\nreplaces. The plan keeps the primary instance resources and previews the\ndevices it would remove, without calling the API. After the apply is\nconfirmed, ApplyOrchestrator removes those devices just before the\nproviders apply, through the same helper and skip rules as destroy. A\nfailure is a warning and never aborts the apply.\n\nAddresses #1771\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1scUm5C9UmDFrCFAJjY\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-05T22:01:49Z",
          "tree_id": "b70c6ec0a8bbbd96c137c719dfe87c7bac8587b1",
          "url": "https://github.com/endavis/infrafoundry/commit/8164150bd51707134ec036b49bd566be042b41aa"
        },
        "date": 1796508156781,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 65.77283869980013,
            "unit": "iter/sec",
            "range": "stddev: 0.0004032570818402746",
            "extra": "mean: 15.203844318840975 msec\nrounds: 69"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10162.423233155914,
            "unit": "iter/sec",
            "range": "stddev: 0.000011722789086826985",
            "extra": "mean: 98.40172732989517 usec\nrounds: 11127"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "93a4ef3ecf44817068e18ef3112fe1f91b4e8a57",
          "message": "fix: find the snapshot layout before emptying the restore target (merges PR #1775, addresses #1773)\n\nrestic 0.20 records `cd /tmp/snap && restic backup .` as path /tmp/snap but\nstores the files at the snapshot root, so `restic restore <id>:/tmp/snap`\nfailed with \"path tmp: not found\" after the Job had already emptied the\ntarget (#1773). The restore Job now checks with `restic ls` whether the full\npath or the path relative to the snapshot's recorded path (rooted at /) holds\nfiles, exits before the delete when neither does, then restores from the one\nfound.\n\nUpdates three existing restore tests that pinned the old script text\n(approved).\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-06T09:29:53Z",
          "tree_id": "063724b8292339afbf92c350e83143e28bb72a42",
          "url": "https://github.com/endavis/infrafoundry/commit/93a4ef3ecf44817068e18ef3112fe1f91b4e8a57"
        },
        "date": 1796549435038,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 46.29089842734863,
            "unit": "iter/sec",
            "range": "stddev: 0.00029640054682156437",
            "extra": "mean: 21.60251872340418 msec\nrounds: 47"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 5925.828474953438,
            "unit": "iter/sec",
            "range": "stddev: 0.000025157790620221835",
            "extra": "mean: 168.7527751143451 usec\nrounds: 6550"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "e186652bf919a437c19bfc28d74de624ee109dea",
          "message": "docs: add runbook for redeploying a k3s cluster with operator-exposed workloads (merges PR #1778, addresses #1777)\n\nDocument the destroy and apply order that keeps tailnet device names and\nrestores the data from a pinned snapshot id.\n\nAddresses #1777\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Sonnet 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-06T09:50:00Z",
          "tree_id": "2bfc07ef3918b5ebfd4c1f3803fa7cf4122cb6d4",
          "url": "https://github.com/endavis/infrafoundry/commit/e186652bf919a437c19bfc28d74de624ee109dea"
        },
        "date": 1796550643008,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 82.80407719210726,
            "unit": "iter/sec",
            "range": "stddev: 0.0003355086753725161",
            "extra": "mean: 12.076700011763652 msec\nrounds: 85"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12988.909384540817,
            "unit": "iter/sec",
            "range": "stddev: 0.0000055789224875143",
            "extra": "mean: 76.98875790065819 usec\nrounds: 14081"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "ddf86823d44c31fbbc720d4524ef80af284be496",
          "message": "feat: remove hosted tailnet devices when their instance is destroyed (merges PR #1780, addresses #1776)\n\nAn instance's tailscale block takes an optional cleanup_devices list of\nexact hostname and tag pairs for devices it hosts but does not own, such\nas the Kubernetes operator and its proxies. After destroy they are\nremoved through the Tailscale API with the instance's OAuth client, but\nonly when offline; online or unknown devices are skipped and reported.\nAn apply that replaces an instance ignores the list. The destroy prompt\npreviews the devices from config without calling the API. The k3s-cluster\nblueprint gains a ts_cleanup_devices input. ADR-0047 records the design.\n\nAddresses #1776\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Sonnet 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-06T10:14:15Z",
          "tree_id": "3ccdfa1ad212894833564d4a1d1d812e31ab227b",
          "url": "https://github.com/endavis/infrafoundry/commit/ddf86823d44c31fbbc720d4524ef80af284be496"
        },
        "date": 1796552095689,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 65.8947165867211,
            "unit": "iter/sec",
            "range": "stddev: 0.0003169858920256068",
            "extra": "mean: 15.175723514706137 msec\nrounds: 68"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10370.03976558431,
            "unit": "iter/sec",
            "range": "stddev: 0.000006297258276310847",
            "extra": "mean: 96.4316456450593 usec\nrounds: 11068"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "969bddb36c1c970a17374597eedf0232154d167e",
          "message": "fix: stop credential loader tests leaking KUBECONFIG (merges PR #1781, addresses #1779)\n\ntest_load_and_apply cleared KUBECONFIG with monkeypatch.delenv, which records\nnothing to undo when the variable is unset, so the value load_and_apply wrote\nstayed in os.environ. In a single-process run (mutmut's clean run) a later\nvalidator test then saw KUBECONFIG set instead of the default kubeconfig and\nfailed, aborting the mutation workflow (#1779).\n\n- test_load_and_apply and test_apply_to_environment set a placeholder with\n  monkeypatch.setenv first, so the undo removes what the code wrote.\n- The default-kubeconfig validator test clears KUBECONFIG itself.\n\nNo assertion changes.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-06T10:22:47Z",
          "tree_id": "d44b025a20b0eabb16eabfe00e9c4e4bad430f9b",
          "url": "https://github.com/endavis/infrafoundry/commit/969bddb36c1c970a17374597eedf0232154d167e"
        },
        "date": 1796552612458,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 79.11592970419052,
            "unit": "iter/sec",
            "range": "stddev: 0.000943486317361529",
            "extra": "mean: 12.639679565656841 msec\nrounds: 99"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13234.379976450366,
            "unit": "iter/sec",
            "range": "stddev: 0.000003522675287491064",
            "extra": "mean: 75.56077442082126 usec\nrounds: 14332"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "5738e1cf013fd299376f96d7428ed86d2dfaba98",
          "message": "feat: copy the state database to another backend (merges PR #1782, addresses #1762)\n\nAdds `foundry state copy-db --to <connection>`, which copies every table of the\ncurrent state database into another backend (normally SQLite to PostgreSQL),\nverifies it and prints the variables to switch, without switching (#1762).\n\n- One target transaction: the target ends up complete or untouched. Rows keep\n  their ids; only columns present on both sides are copied; PostgreSQL id\n  sequences are advanced past the copied ids; over-long values for the\n  target's column lengths are refused before any write.\n- Verification: per-table row counts, and every audit entry's checksum is\n  re-checked on the target (entries already failing on the source are\n  reported, not blocking).\n- Refuses a non-empty target without --force, the same database, and any\n  unexpired lock; --dry-run writes nothing; connection strings are printed\n  with the password masked, and --to can come from INFRAFOUNDRY_STATE_COPY_TO.\n- StateManager() now uses INFRAFOUNDRY_STATE_CONNECTION when it is set, so the\n  printed variables actually switch the backend.\n- New optional `postgres` extra with psycopg 3; docs use postgresql+psycopg://.\n- ADR-0048; ADR-0007 links #1762.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-06T12:10:31Z",
          "tree_id": "553559eaf8c927a907da8d107a5c0718e076c328",
          "url": "https://github.com/endavis/infrafoundry/commit/5738e1cf013fd299376f96d7428ed86d2dfaba98"
        },
        "date": 1796559085925,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 79.02006187185175,
            "unit": "iter/sec",
            "range": "stddev: 0.00015390934834805774",
            "extra": "mean: 12.655014135799055 msec\nrounds: 81"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12981.904504889653,
            "unit": "iter/sec",
            "range": "stddev: 0.000005842102456140726",
            "extra": "mean: 77.03030010915182 usec\nrounds: 13715"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "1c1e5f8a1c659085060d3dd521cc36d75e54bf5d",
          "message": "refactor: render state database urls one way when logging (merges PR #1785, addresses #1784)\n\nAdd infrafoundry.core.state.urls.display_url, which renders a connection\nstring with SQLAlchemy's render_as_string(hide_password=True). StateManager's\ndebug log line and state copy-db both use it, replacing copy-db's private\n_masked helper, so connection details are rendered one way everywhere.\n\nAddresses #1784\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-06T20:57:44Z",
          "tree_id": "1341df78948d38d608e536e2967a8e5994d615f4",
          "url": "https://github.com/endavis/infrafoundry/commit/1c1e5f8a1c659085060d3dd521cc36d75e54bf5d"
        },
        "date": 1796590706229,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 46.1476119815577,
            "unit": "iter/sec",
            "range": "stddev: 0.0005542091693664309",
            "extra": "mean: 21.669593659573046 msec\nrounds: 47"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6230.967481545136,
            "unit": "iter/sec",
            "range": "stddev: 0.000009566434697686988",
            "extra": "mean: 160.48872072624317 usec\nrounds: 6499"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "bb27d659f7fbeed91479f4ab1a2f7a06949d3c7a",
          "message": "fix: shard the mutation testing run so every mutant is tested (merges PR #1787, addresses #1786)\n\nThe single mutmut job hit its 180-minute limit with about 109k mutants,\nleaving roughly 39k untested and understating the score. Split the run\nacross 8 matrix jobs, each running mutmut on its share of modules chosen\nby tools/mutation_shards.py, and add a merge job that combines the\nper-shard results into one summary and the mutation-results artifact.\nThe score is now killed mutants over tested mutants.\n\nAddresses #1786\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-06T21:21:45Z",
          "tree_id": "116e9ec725ea55cc4f61f90d61180c67adec24a9",
          "url": "https://github.com/endavis/infrafoundry/commit/bb27d659f7fbeed91479f4ab1a2f7a06949d3c7a"
        },
        "date": 1796592152582,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 63.843111366397956,
            "unit": "iter/sec",
            "range": "stddev: 0.00046792499781180436",
            "extra": "mean: 15.663397014925595 msec\nrounds: 67"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10479.048477854541,
            "unit": "iter/sec",
            "range": "stddev: 0.000006944204632515725",
            "extra": "mean: 95.42851167387079 usec\nrounds: 11136"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "68797ad6fa47375a6715914f223fc0afef8e93b0",
          "message": "feat: add s3 bucket resource to the aws provider (merges PR #1789, addresses #1783)\n\nAdd an aws `bucket` type: versioning (on by default), SSE-S3 or KMS\nencryption, public access block (all four flags on by default), lifecycle\nrules (object and noncurrent-version expiry, multipart abort),\nforce_destroy false and prevent_destroy true by default, bucket_names and\nbucket_arns outputs, plan-time validation and docs with a Terraform state\nbucket example.\n\nAddresses #1783\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-06T21:28:08Z",
          "tree_id": "b407a161bdaf77ebf1e76f8cb2c4c6e044cd4a27",
          "url": "https://github.com/endavis/infrafoundry/commit/68797ad6fa47375a6715914f223fc0afef8e93b0"
        },
        "date": 1796592530834,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 63.00371184596355,
            "unit": "iter/sec",
            "range": "stddev: 0.0006798547254277956",
            "extra": "mean: 15.872080718750015 msec\nrounds: 64"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10566.645795093527,
            "unit": "iter/sec",
            "range": "stddev: 0.0000068870334066101895",
            "extra": "mean: 94.63741090520284 usec\nrounds: 11224"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "f0b9cdd6e01921b29a50fe29dac903177b22cdd8",
          "message": "feat: s3 backend lockfile locking (use_lockfile) (merges PR #1790, addresses #1788)\n\nAdd use_lockfile to the S3 backend config and render use_lockfile = true in\nthe generated backend block. Off by default, so existing configs render as\nbefore; it may be set together with dynamodb_table while migrating.\n\nsupports_locking() counts either mode. An S3 backend with neither logs a\nwarning at render time instead of failing, as it passes today.\nstate backend validate shows the lock file setting and the locking mode in\nuse, notes that DynamoDB locking is deprecated, and recommends use_lockfile.\nThe unreachable S3 \"not configured\" branch is gone.\n\nAddresses #1788\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-06T21:58:18Z",
          "tree_id": "837746fb8a65ea63ddfe6f885c0baac05394a4ad",
          "url": "https://github.com/endavis/infrafoundry/commit/f0b9cdd6e01921b29a50fe29dac903177b22cdd8"
        },
        "date": 1796594350378,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 83.91807646468322,
            "unit": "iter/sec",
            "range": "stddev: 0.00005318023370007973",
            "extra": "mean: 11.916383717646916 msec\nrounds: 85"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12509.570954995474,
            "unit": "iter/sec",
            "range": "stddev: 0.0000105592691744773",
            "extra": "mean: 79.9387927529735 usec\nrounds: 13771"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "c05865e339310e52620354255bedaa857fc2392e",
          "message": "feat: implement state backend migrate and refuse silent backend switches (merges PR #1795, addresses #1794)\n\nstate backend migrate moves each provider's local Terraform state to the\nenvironment's configured remote backend:\n- it renders backend.tf as infra plan does, with the per-provider locations;\n- it backs up terraform.tfstate, then runs terraform init -migrate-state\n  -force-copy;\n- it checks that the remote state lists the same addresses, removes the local\n  state file, and stops at the first failure.\nIt takes -P and --dry-run, holds the environment lock, and rejects --to local.\n\nTerraformRunner.initialize no longer reconfigures silently. When a directory\ngains a backend while its local state still holds resources, it refuses and\nnames state backend migrate. Directories with no or empty local state keep\n-reconfigure.\n\nAddresses #1794\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-07T09:38:05Z",
          "tree_id": "e2cdf7158e4fad2bb0fd0d0af4fa78a9811bd40b",
          "url": "https://github.com/endavis/infrafoundry/commit/c05865e339310e52620354255bedaa857fc2392e"
        },
        "date": 1796636326755,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 89.41791773879638,
            "unit": "iter/sec",
            "range": "stddev: 0.0016635569488637938",
            "extra": "mean: 11.183440917525672 msec\nrounds: 97"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12974.123777783265,
            "unit": "iter/sec",
            "range": "stddev: 0.000003918618806857261",
            "extra": "mean: 77.07649604148128 usec\nrounds: 13894"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "35e193887444a68b924d77d89d999f0e012ae048",
          "message": "chore: load per-config settings from the config repository's infrafoundry.env (merges PR #1801, addresses #1798)\n\n* chore: load per-config settings from the config repository's infrafoundry.env\n\nAfter .envrc.local, .envrc reads $INFRAFOUNDRY_CONFIG_REPO/infrafoundry.env:\nKEY=VALUE data that is never sourced or eval'd. It skips lines without \"=\"\nand keys that are not upper-case identifiers, strips surrounding double\nquotes, and leaves any key that .envrc.local or the parent shell already set.\nCloning a config repo now carries its runtime settings (state database\nconnection without password, log level, TLS flags), and .envrc.local keeps\nonly machine settings.\n\ntests/test_envrc_config_env.py cuts the loader block out of .envrc by its\nmarkers and runs it in bash. The docs describe both files and the\nprecedence, and the .envrc template divergence is recorded.\n\nAddresses #1798\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* chore: drop a nosec comment bandit never reads\n\nAddresses #1798\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-07T11:02:49Z",
          "tree_id": "aa14e2bd231d831b383f392761cf7baf850145ca",
          "url": "https://github.com/endavis/infrafoundry/commit/35e193887444a68b924d77d89d999f0e012ae048"
        },
        "date": 1796641412671,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 44.060815362263405,
            "unit": "iter/sec",
            "range": "stddev: 0.00019491081125818426",
            "extra": "mean: 22.695903191488963 msec\nrounds: 47"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 5878.009150014332,
            "unit": "iter/sec",
            "range": "stddev: 0.000010664493695396352",
            "extra": "mean: 170.1256283341379 usec\nrounds: 6261"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "28fef93bc2089b13450dbbc74a8e3f2ab349daee",
          "message": "chore: default the sops age key to the config repository's secrets/age.key (merges PR #1803, addresses #1802)\n\nAfter the infrafoundry.env loader, .envrc sets SOPS_AGE_KEY_FILE to\n$INFRAFOUNDRY_CONFIG_REPO/secrets/age.key when it is unset and the file\nexists, so every directory that uses a config repo finds the same key\ninstead of each machine hard-coding the path in .envrc.local. A value\nalready set wins; without the file nothing changes. The CLI's per-env key\nswitch still applies on top.\n\ntests/test_envrc_age_key.py runs the marked block from .envrc in bash. The\ndirenv guide, the config-repo layout, the .envrc.local example and the\ntemplate divergence entry describe the default.\n\nAddresses #1802\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-07T11:25:44Z",
          "tree_id": "7b6ff075a47c05edc28b839ae3fadc8fb263b98c",
          "url": "https://github.com/endavis/infrafoundry/commit/28fef93bc2089b13450dbbc74a8e3f2ab349daee"
        },
        "date": 1796642799287,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 82.97876449642285,
            "unit": "iter/sec",
            "range": "stddev: 0.00007571963973045033",
            "extra": "mean: 12.051276083329839 msec\nrounds: 84"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12817.720869339157,
            "unit": "iter/sec",
            "range": "stddev: 0.000006206139817166376",
            "extra": "mean: 78.01698993087504 usec\nrounds: 13904"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "38cd71fa04f3251757e16c7d536083e80638fd71",
          "message": "feat: read the config repository's infrafoundry.env without direnv (merges PR #1804, addresses #1799)\n\n* feat: read the config repository's infrafoundry.env without direnv\n\nThe CLI now reads <config repo>/infrafoundry.env at startup, once the\nconfig repository is resolved and before any manager is created, so\ntimers, cron and CI use the same settings as a direnv shell.\n\nThe parser follows the .envrc loader rules from #1798. Only\nINFRAFOUNDRY_* plus an explicit allow-list are applied, keys already\nset in the environment win, and unknown keys warn and are not applied.\nconfig doctor reports the keys taken from the file and warns on a state\ndatabase mismatch.\n\nAddresses #1799\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* fix: match the .envrc loader's key rules in the infrafoundry.env parser\n\nDo not strip whitespace around the key, so \" KEY=1\" and \"KEY =1\" are\nrejected as the shell loader rejects them. Split lines on \"\\n\" only and\nread the file without newline translation. CRLF tolerance (one trailing\n\"\\r\" dropped) is the one intentional difference and is documented.\n\nAddresses #1799\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* test: assert the full masked url in the doctor state mismatch check\n\nAddresses #1799\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-07T12:03:12Z",
          "tree_id": "ef3bf9af79cf4e11b2717d81ddf314cf6791c69e",
          "url": "https://github.com/endavis/infrafoundry/commit/38cd71fa04f3251757e16c7d536083e80638fd71"
        },
        "date": 1796645048348,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 81.70116222500288,
            "unit": "iter/sec",
            "range": "stddev: 0.0006069525971134426",
            "extra": "mean: 12.239727964285578 msec\nrounds: 84"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12753.762991144094,
            "unit": "iter/sec",
            "range": "stddev: 0.000004941646108854867",
            "extra": "mean: 78.40823141329942 usec\nrounds: 13975"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "6f07113027e32225158d58a5c174ba65cfcd5f0a",
          "message": "feat: resolve the state database password from the config repository's sops secrets (merges PR #1805, addresses #1800)\n\n* feat: resolve the state database password from the config repository's sops secrets\n\nAdd INFRAFOUNDRY_STATE_PASSWORD_SECRET=<path relative to the config repo>#<dotted.key>.\nWhen a PostgreSQL state URL has no password, StateManager decrypts the named\nkey through SecretManager and sets the password on the URL in memory only.\nPrecedence: password in the URL, the named secret, then libpq (~/.pgpass).\nErrors name the setting and the reference, never the value. state copy-db --to\npicks the setting up through StateManager.\n\nAddresses #1800\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n* fix: log the state password resolution without naming the secret setting\n\nCodeQL (py/clear-text-logging-sensitive-data) flagged the debug line\nbecause the logged constant name contains PASSWORD and SECRET. It only\never held the variable name; log a fixed message instead.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1satPZzcTqThwpZAogj\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-07T12:16:47Z",
          "tree_id": "7f2f9532371d5ddd722382afaa8a84538f3268bd",
          "url": "https://github.com/endavis/infrafoundry/commit/6f07113027e32225158d58a5c174ba65cfcd5f0a"
        },
        "date": 1796645855078,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 64.48752434880743,
            "unit": "iter/sec",
            "range": "stddev: 0.0004868762282975547",
            "extra": "mean: 15.506875323529039 msec\nrounds: 68"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10560.387341246022,
            "unit": "iter/sec",
            "range": "stddev: 0.000009610680294738771",
            "extra": "mean: 94.69349633552456 usec\nrounds: 11325"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "a14d2db6a9818acf616cc166c325752f3511871d",
          "message": "chore: synchronize with pyproject-template cff4fcb (merges PR #1808, addresses #1807)\n\nSyncs pyproject-template from c414996 to cff4fcb. Takes the following\ntemplate improvements:\n- endavis/pyproject-template#1372 (doit tasks renamed to <target>_<action>, ADR-9033)\n- endavis/pyproject-template#1374 (doc command guard: every `doit <name>` in docs is a real task)\n- endavis/pyproject-template#1353 (one tracking issue for surviving mutants)\n- endavis/pyproject-template#1371 (doit repo_actions_policy)\n- endavis/pyproject-template#1368 (Actions event policy for the dependabot workflows)\n- endavis/pyproject-template#1364 (distinct dependabot catch-all group names)\n- endavis/pyproject-template#1360 (helper annotations for tests/ as a package)\n- endavis/pyproject-template#1359, #1355 (mutant-killing test, filelock bump)\n- setup-uv 10.4.2 and minor dependency floors; uv.lock moves no major version\n\nLocal tasks follow the rule too: plan/apply/destroy become\ninfra_plan/infra_apply/infra_destroy (an `infra` target is added to\nNAMING_TARGETS), lint_blueprints becomes code_lint_blueprints and\ntest_integration becomes code_test_integration. Local docs, .copilot\ncommands, scripts and the hook test use the new names.\n\nThe mutants report job needs [mutate, merge], since the sharded run's\ncombined artifact comes from merge. The tests.* helper imports stay:\nupstream's #1351 fix assumes a global ignore_missing_imports. Each local\ndeviation is recorded in docs/development/pyproject-template-divergences.md.\n\nBREAKING CHANGE: doit task names changed with no aliases, for example\n`doit check` is now `doit code_check`, `doit pr` is `doit pr_create`,\n`doit issue` is `doit issue_create` and `doit plan` is `doit infra_plan`.\nSee ADR-9033 for the full table.\n\nAddresses #1807\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1seJg9hP5oAAH8MdRKN\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-07T15:30:31Z",
          "tree_id": "71f902168aa8314e82b61dc7523a078235b58b19",
          "url": "https://github.com/endavis/infrafoundry/commit/a14d2db6a9818acf616cc166c325752f3511871d"
        },
        "date": 1796657487144,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 79.71442086909838,
            "unit": "iter/sec",
            "range": "stddev: 0.0007849787137730792",
            "extra": "mean: 12.54478159782572 msec\nrounds: 92"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 11900.461352296763,
            "unit": "iter/sec",
            "range": "stddev: 0.000025993213660750103",
            "extra": "mean: 84.03035566406862 usec\nrounds: 13718"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "0715c8d589e97c1b84dd4e3e8444a5b7b42ffce4",
          "message": "feat: default the sops age key to the config repository's secrets/age.key without direnv (merges PR #1810, addresses #1806)\n\nAt startup, after infrafoundry.env is read, foundry sets SOPS_AGE_KEY_FILE to\n<config repo>/secrets/age.key (made absolute) when the variable is unset or empty and the\nfile exists, mirroring the .envrc block. A value already set wins; infrafoundry.env may now\nset SOPS_AGE_KEY_FILE. The per-environment envs/<env>/age.key override is unchanged.\n\nconfig doctor's SOPS/Age Keys check reports the key in use and its source:\nSOPS_AGE_KEY_FILE, config repo default, or SOPS default.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-07T15:48:47Z",
          "tree_id": "312193dabe7fc50a014fa9b9b80e113ed64fb111",
          "url": "https://github.com/endavis/infrafoundry/commit/0715c8d589e97c1b84dd4e3e8444a5b7b42ffce4"
        },
        "date": 1796658579870,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 83.24712391665363,
            "unit": "iter/sec",
            "range": "stddev: 0.00008581484992502632",
            "extra": "mean: 12.01242701190725 msec\nrounds: 84"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12892.159135870497,
            "unit": "iter/sec",
            "range": "stddev: 0.000004963704961140087",
            "extra": "mean: 77.56652624754298 usec\nrounds: 13887"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "2b92970dc8666d950557f1f9ad33731101d8f3a6",
          "message": "docs: add a guide for running infrafoundry from more than one controller (merges PR #1811, addresses #1763)\n\nNew guide docs/guides/multiple-controllers.md: what is shared (config repo,\nTerraform state on a locking remote backend, the state database on\nPostgreSQL) versus kept per controller (age key, SSH keys, secret-backend\nsessions, tools; generated/ is rebuilt), the switch-over order with\nverification, how environment and Terraform locks behave across\ncontrollers, and security for an additional controller.\n\nLinked from mkdocs nav, docs/index.md, state-management.md and\nseparate-config-repo.md. direnv.md's list of keys infrafoundry.env may set\nnow includes SOPS_AGE_KEY_FILE (added in #1806).\n\nAddresses #1763\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-07T16:44:33Z",
          "tree_id": "aa94dc3501c941123b9e3fe67924d318e9ec235a",
          "url": "https://github.com/endavis/infrafoundry/commit/2b92970dc8666d950557f1f9ad33731101d8f3a6"
        },
        "date": 1796661925544,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 63.76577277677507,
            "unit": "iter/sec",
            "range": "stddev: 0.00023841643682108132",
            "extra": "mean: 15.682394432836269 msec\nrounds: 67"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10517.99525626753,
            "unit": "iter/sec",
            "range": "stddev: 0.000006749372312400006",
            "extra": "mean: 95.07515221630412 usec\nrounds: 11280"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "6fe5b1b5c3d09e8f2687c23ec72cd9453754c098",
          "message": "fix: warn about a moved state location once and only for existing remote state (merges PR #1812, addresses #1796)\n\nThe per-provider state location warning (#1464) printed twice, once styled\nand once through the logger's console handler, on every run that loaded\nresources, even for providers that never had remote state. It also pointed\nonly at a manual terraform init -migrate-state.\n\n- The orchestrator now logs the message at debug level and shows each\n  (env, provider, location) warning at most once per process.\n- It warns only when the provider's recorded backend\n  (.terraform/terraform.tfstate) is the configured remote type at the\n  bare location the derived location leaves behind. Local-only,\n  uninitialised and already-moved providers get no warning.\n- The message names the fixes in order of effort: pin with\n  backend.bare_key_provider, use {provider}, or move the state with\n  terraform init -migrate-state.\n- read_recorded_backend in core/backend_keys.py is the one parser of the\n  recorded backend; TerraformRunner.recorded_backend_type delegates to it.\n\nTwo existing tests asserted the old behaviour and were rewritten to the new\ncontract, with the repo admin's approval. state-management.md and ADR-0025\ndescribe the new rule.\n\nAddresses #1796\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-07T17:05:15Z",
          "tree_id": "0f2cf1826dbf5b1b99cf5ce455868728449e806a",
          "url": "https://github.com/endavis/infrafoundry/commit/6fe5b1b5c3d09e8f2687c23ec72cd9453754c098"
        },
        "date": 1796663165425,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 44.29231581574942,
            "unit": "iter/sec",
            "range": "stddev: 0.0008750861265298445",
            "extra": "mean: 22.577279638298364 msec\nrounds: 47"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6053.731273650717,
            "unit": "iter/sec",
            "range": "stddev: 0.000021556806779993254",
            "extra": "mean: 165.18737862590118 usec\nrounds: 6550"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "033ada7b4c2a536f82e2db8afe3abafb0400c396",
          "message": "fix: print state backend migrate backup paths below the report table (merges PR #1813, addresses #1797)\n\nThe Detail column carried the absolute backup path, which wrapped over many\nlines in an 80-column terminal. The table now holds only the detail text,\nand each provider with a backup gets one line after it,\n\"Backup for <provider>: <absolute path>\", printed with soft wrap so the\npath stays on one line and can be copied.\n\nAddresses #1797\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-07T17:56:26Z",
          "tree_id": "78aa604ae60fda6c6d54a11a130281234810b2b5",
          "url": "https://github.com/endavis/infrafoundry/commit/033ada7b4c2a536f82e2db8afe3abafb0400c396"
        },
        "date": 1796666243260,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 50.81775100324254,
            "unit": "iter/sec",
            "range": "stddev: 0.0005641791429841811",
            "extra": "mean: 19.67816324528397 msec\nrounds: 53"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7980.594398075583,
            "unit": "iter/sec",
            "range": "stddev: 0.00001190892290536243",
            "extra": "mean: 125.30394982122347 usec\nrounds: 8669"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "97505b6dd5aac82ea02e205c2ddb28cf2ddd191f",
          "message": "fix: migrate local state that holds outputs but no resources (merges PR #1816, addresses #1815)\n\nstate backend migrate skipped a provider as \"no local state\" when its\nterraform.tfstate listed no resources, yet terraform init still demands\nthe migration of that file, so infra plan failed at init. The skip now\ndepends on the state file being missing or empty.\n\nAddresses #1815\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-07T20:55:04Z",
          "tree_id": "2a7527e861b1fb111ed313ee6c1bf803d1df3824",
          "url": "https://github.com/endavis/infrafoundry/commit/97505b6dd5aac82ea02e205c2ddb28cf2ddd191f"
        },
        "date": 1796676950138,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 89.14803532648585,
            "unit": "iter/sec",
            "range": "stddev: 0.0001228697869028546",
            "extra": "mean: 11.21729712088114 msec\nrounds: 91"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 11858.915081485446,
            "unit": "iter/sec",
            "range": "stddev: 0.000009491370946751414",
            "extra": "mean: 84.32474582445026 usec\nrounds: 15147"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "eec1e324ab611b51f565fa692b59cb3a525f671d",
          "message": "feat: let host playbooks consume outputs references as variables (merges PR #1819, addresses #1817)\n\nAdd ansible.vars to host entries. Values may be outputs.<provider>.<name>\nreferences, secret:// URIs or literals. The runner writes the resolved\nvalues to a mode-0600 extra-vars file passed with -e @path and deletes it\nafter the run. The producer provider is ordered first; apply fails on a\nmissing output, plan uses a placeholder with a warning.\n\nAddresses #1817\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-07T21:37:14Z",
          "tree_id": "d3fc976a3ec5d702d17a2abf987595b36791fd3b",
          "url": "https://github.com/endavis/infrafoundry/commit/eec1e324ab611b51f565fa692b59cb3a525f671d"
        },
        "date": 1796679479855,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 66.5629524544294,
            "unit": "iter/sec",
            "range": "stddev: 0.00046114994889625936",
            "extra": "mean: 15.023372057972102 msec\nrounds: 69"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10183.526831996864,
            "unit": "iter/sec",
            "range": "stddev: 0.000013492199240409672",
            "extra": "mean: 98.19780676160032 usec\nrounds: 11033"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "955347b4693c9ac2524642be04b5c7ed51462fc1",
          "message": "feat: add iam user, policy and access key resources to the aws provider (merges PR #1820, addresses #1818)\n\nAdd iam_user, iam_policy (inline user policy) and iam_access_key to the\naws provider, rendered into iam.tf. Access key id and secret are\nsensitive Terraform outputs consumable as outputs.aws.*. A new\nIamValidator checks user references and policy statement shape.\n\nAddresses #1818\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-07T21:47:30Z",
          "tree_id": "6f5729c30a916558ddca6b470fc5eafdb4b9b170",
          "url": "https://github.com/endavis/infrafoundry/commit/955347b4693c9ac2524642be04b5c7ed51462fc1"
        },
        "date": 1796680095609,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 64.28010424989253,
            "unit": "iter/sec",
            "range": "stddev: 0.0005209603772969061",
            "extra": "mean: 15.556913164179754 msec\nrounds: 67"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10613.50325392473,
            "unit": "iter/sec",
            "range": "stddev: 0.000007384258484974452",
            "extra": "mean: 94.21959706190448 usec\nrounds: 11436"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "f524679a892d5c566f1aa94c8b50b874b76939f0",
          "message": "feat: add an api_key resource to the oci provider (merges PR #1823, addresses #1822)\n\nAn api_key renders a tls_private_key (RSA 2048) and an\noci_identity_api_key on the named iam_user. The fingerprint, user OCID,\ntenancy OCID and the private key (sensitive) are outputs, so another\nprovider or a host's ansible.vars can consume them through outputs.oci.*.\nhashicorp/tls is required only when an api_key is declared. The\nvalidator rejects a missing or unknown user and more than three keys per\nuser, counted across the whole environment.\n\nAddresses #1822\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-07T22:15:21Z",
          "tree_id": "f582ee13f12f15a7135e1cbd6a8314afc19c5dab",
          "url": "https://github.com/endavis/infrafoundry/commit/f524679a892d5c566f1aa94c8b50b874b76939f0"
        },
        "date": 1796681773474,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 71.28211839443813,
            "unit": "iter/sec",
            "range": "stddev: 0.00038590689071797533",
            "extra": "mean: 14.028763770270135 msec\nrounds: 74"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 11269.20682961891,
            "unit": "iter/sec",
            "range": "stddev: 0.000006776485106954131",
            "extra": "mean: 88.73738987305613 usec\nrounds: 12363"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "aab9c598d4f726b7cdd1840f3785c2437f1325a5",
          "message": "feat: resolve secret://env uris in provider settings (merges PR #1825, addresses #1824)\n\nProvider settings may now read a value from the controller's\nenvironment with secret://env/<VAR>, so a shared settings.yaml can leave\nper-controller identity, such as an OCI user and API key, to each\nmachine. The env backend is opened for settings only: the\nterraform_secrets and Tailscale-auth bridges, collectors and OPNsense\ncomponent fields still reject it. Offline checks report an unset\nvariable; resolution errors name the URI and variable, never a value.\n\nAddresses #1824\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-07T22:31:04Z",
          "tree_id": "e28e663574e5fc32ece62205a28259fa0b0f7648",
          "url": "https://github.com/endavis/infrafoundry/commit/aab9c598d4f726b7cdd1840f3785c2437f1325a5"
        },
        "date": 1796682708741,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 85.28310486040854,
            "unit": "iter/sec",
            "range": "stddev: 0.0007099631559101718",
            "extra": "mean: 11.725651893617158 msec\nrounds: 94"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12996.44835533611,
            "unit": "iter/sec",
            "range": "stddev: 0.000004911323029692416",
            "extra": "mean: 76.9440983150922 usec\nrounds: 13650"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "2b1dbd10dbf7b188c4834e7f35764b6669430bff",
          "message": "feat: let an oci iam_user turn off console login and other capabilities (merges PR #1827, addresses #1826)\n\nAn iam_user may declare capabilities (console_password, api_keys,\nauth_tokens, customer_secret_keys, smtp_credentials). They render as an\noci_identity_user_capabilities_management resource for that user, since\ncapabilities on oci_identity_user itself are read-only in the provider.\nOnly the given keys are set; a user without the block renders as before.\nThe validator rejects unknown keys and non-boolean values, and warns\nwhen an api_key or customer_secret_key belongs to a user whose matching\ncapability is false.\n\nAddresses #1826\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-07T22:54:38Z",
          "tree_id": "ec6d0a8597167a8d01f879a2c3d4d666cadf8a27",
          "url": "https://github.com/endavis/infrafoundry/commit/2b1dbd10dbf7b188c4834e7f35764b6669430bff"
        },
        "date": 1796684126260,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 95.92297178404719,
            "unit": "iter/sec",
            "range": "stddev: 0.0003192729728120482",
            "extra": "mean: 10.425031474747414 msec\nrounds: 99"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13755.979008134924,
            "unit": "iter/sec",
            "range": "stddev: 0.000005903081724247353",
            "extra": "mean: 72.69566196696188 usec\nrounds: 14469"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "e4a9a3472a22b1567748b111dd9d6d43fd5e5559",
          "message": "fix: skip the oci key passphrase variable when the passphrase resolves empty (merges PR #1829, addresses #1828)\n\nDecide whether to declare oci_private_key_password from the resolved\npass_phrase, through the same path that builds the TF_VAR env vars, so a\nsecret:// URI resolving to an empty string counts as unset instead of\ndeclaring a variable that never gets a value.\n\nAddresses #1828\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-07T23:59:59Z",
          "tree_id": "ffb22a36bf990bdf655d55f80d75dd7f81718513",
          "url": "https://github.com/endavis/infrafoundry/commit/e4a9a3472a22b1567748b111dd9d6d43fd5e5559"
        },
        "date": 1796688045675,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 65.54267210559607,
            "unit": "iter/sec",
            "range": "stddev: 0.00011775556830558132",
            "extra": "mean: 15.257235749999571 msec\nrounds: 68"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10324.247508895844,
            "unit": "iter/sec",
            "range": "stddev: 0.00001248946163802747",
            "extra": "mean: 96.85935940012618 usec\nrounds: 11202"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "2c95cee9d1cd58e9eed9cac7515f2ad14e4e7334",
          "message": "feat: manage proxmox corosync links declaratively (merges PR #1831, addresses #1830)\n\nAdd a corosync resource type to the Proxmox provider and a\nProxmoxCorosyncRunner that plans it through the API and applies it by\nediting /etc/pve/corosync.conf on one node over SSH, following the\ndocumented procedure for adding redundant links.\n\nThe change is additive only: it adds links and per-node link addresses\nand refuses to remove a link, re-address an existing one, or change the\nnode set. It refuses when the cluster is not quorate, checks the file is\nunchanged since it was read, keeps a backup, and verifies quorum and\nevery node's link status afterwards. Destroy never removes links.\n\nThe runner is a no-op for a proxmox provider with no corosync resource\nin scope, so existing proxmox environments behave as before.\n\nAddresses #1830\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-08T01:34:06Z",
          "tree_id": "d9a99b1838a83f6e0dcc2bc7a086470272164173",
          "url": "https://github.com/endavis/infrafoundry/commit/2c95cee9d1cd58e9eed9cac7515f2ad14e4e7334"
        },
        "date": 1796693692302,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 61.491242751016486,
            "unit": "iter/sec",
            "range": "stddev: 0.00023922961958400412",
            "extra": "mean: 16.262478285714423 msec\nrounds: 63"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9688.650792019731,
            "unit": "iter/sec",
            "range": "stddev: 0.000006842800050894943",
            "extra": "mean: 103.21354556649642 usec\nrounds: 10556"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "9f1615c2fb5d2900ea786ae76fb949b12165eed6",
          "message": "fix: register the corosync runner under the key its dispatch hook uses (merges PR #1832, addresses #1830)\n\nProxmoxCorosyncRunner had no _tool_name, so the registry derived\n\"proxmoxcorosync\" from the class name and the orchestrator looked for\ngenerate_proxmoxcorosync; plan and apply skipped the runner. Set\n_tool_name to \"proxmox_corosync\", matching generate_proxmox_corosync,\nand test that the registry key and the provider hook agree.\n\nAddresses #1830\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-08T02:01:42Z",
          "tree_id": "b15c1d286fb90bed9d480ee77d1b433ecdde45cc",
          "url": "https://github.com/endavis/infrafoundry/commit/9f1615c2fb5d2900ea786ae76fb949b12165eed6"
        },
        "date": 1796695352509,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 40.65695513855943,
            "unit": "iter/sec",
            "range": "stddev: 0.0005078013369774995",
            "extra": "mean: 24.59603766666704 msec\nrounds: 42"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6004.809024634278,
            "unit": "iter/sec",
            "range": "stddev: 0.000026562223595428672",
            "extra": "mean: 166.53318963143957 usec\nrounds: 6539"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "c2227b3bf4776f1a81ce28a2b0f50938d3b18957",
          "message": "feat: resolve secret uris in handler env and give the reverse-proxy handler its own ssh key (merges PR #1834, addresses #1833)\n\nScript handlers now resolve custom env values that are whole secret://\nURIs (env_secrets, bitwarden) when they run, through the environment's\nsecret lookup; an unresolvable URI fails the handler naming the URI,\nnever a value.\n\nThe reverse-proxy blueprint takes an optional automation key pair. The\nVM's cloud-init adds the public key (through a new generic\ncloud_init_extra VM setting), an existing VM gets it installed once\nthrough the operator's agent, and the after_apply handler loads the\nprivate key from stdin into a private short-lived ssh-agent and reaches\nthe VM through a ProxyCommand hop, so it no longer depends on the\njumphost user's agent and the key never lands on disk or the jumphost.\nWithout the inputs nothing changes.\n\nAddresses #1833\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-08T10:10:01Z",
          "tree_id": "fc98967418b3aa874130ece073665b938e697f85",
          "url": "https://github.com/endavis/infrafoundry/commit/c2227b3bf4776f1a81ce28a2b0f50938d3b18957"
        },
        "date": 1796724644333,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 90.76082808371966,
            "unit": "iter/sec",
            "range": "stddev: 0.00030198053915116634",
            "extra": "mean: 11.017969107527087 msec\nrounds: 93"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12770.004859065435,
            "unit": "iter/sec",
            "range": "stddev: 0.0000069261836616555635",
            "extra": "mean: 78.308505833504 usec\nrounds: 13714"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "8c77ffe5fe7dc97d13e7ee67d241bf68823381d7",
          "message": "feat: read bitwarden ssh key items and accept a secret public key in the reverse-proxy blueprint (merges PR #1838, addresses #1837)\n\nThe Bitwarden backend resolves private_key, public_key and fingerprint\nfrom an SSH Key item's sshKey section; a same-named custom field on such\nan item is an error, and other items keep falling back to custom fields.\n\nA string in a Proxmox VM's cloud_init_extra that is wholly a secret://\nURI is bound through the terraform_secrets bridge: generated files hold\nonly a Terraform expression and the value is resolved at apply. The\nreverse-proxy automation_ssh_public_key can therefore be a secret://\nURI, such as an SSH Key item's public_key, alongside the private key.\n\nAddresses #1837\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-08T11:20:51Z",
          "tree_id": "5ff58a5c2e2638d641cc40f544aec627f7337de6",
          "url": "https://github.com/endavis/infrafoundry/commit/8c77ffe5fe7dc97d13e7ee67d241bf68823381d7"
        },
        "date": 1796728908915,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 39.31870281780253,
            "unit": "iter/sec",
            "range": "stddev: 0.00455142903430656",
            "extra": "mean: 25.43318899999989 msec\nrounds: 47"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6164.346397335242,
            "unit": "iter/sec",
            "range": "stddev: 0.000011445946484117985",
            "extra": "mean: 162.22320024589885 usec\nrounds: 6507"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "bbf38a077c408b58ada2aa955b925758e80edef5",
          "message": "fix: wait through the boot-time pam_nologin refusal in the reverse-proxy hook (merges PR #1842, addresses #1839)\n\nThe readiness loop read the \"System is booting up\" login rejection as a\nrefused automation key, ran the one-shot key install, failed, and needed a\nsecond apply. rp_auth_error now ignores that message so the loop keeps waiting.\n\nAddresses #1839\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-08T12:24:22Z",
          "tree_id": "eb173da252ccdf0690e53d4f9ebfc7350f8df135",
          "url": "https://github.com/endavis/infrafoundry/commit/bbf38a077c408b58ada2aa955b925758e80edef5"
        },
        "date": 1796732714169,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 80.77548248089347,
            "unit": "iter/sec",
            "range": "stddev: 0.0005999510814330568",
            "extra": "mean: 12.379994142858123 msec\nrounds: 84"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12635.008178547761,
            "unit": "iter/sec",
            "range": "stddev: 0.000009256593172648233",
            "extra": "mean: 79.14518026967653 usec\nrounds: 13796"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "1b2f00d7439a70d3527e018aef6eaac65b21a48e",
          "message": "docs: state that adding the reverse-proxy automation key replaces an existing proxmox vm (merges PR #1843, addresses #1840)\n\nThe key reaches the vm through cloud_init_extra, which changes the rendered\nuser-data snippet that vms.tf.j2 references via user_data_file_id, so the plan\nshows the vm replaced. The README, guide, blueprint input description, vm.yaml\ncomment and ADR-0041 amendment claimed an in-place install. Warn about the\nreplacement, the downtime and the certificate reinstall.\n\nAddresses #1840\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-08T12:31:30Z",
          "tree_id": "98536b5b9664151ea6f6925f3c53ce7229e14d8f",
          "url": "https://github.com/endavis/infrafoundry/commit/1b2f00d7439a70d3527e018aef6eaac65b21a48e"
        },
        "date": 1796733131466,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 66.1978207610244,
            "unit": "iter/sec",
            "range": "stddev: 0.0003305828084527182",
            "extra": "mean: 15.106237463768213 msec\nrounds: 69"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10331.665321291224,
            "unit": "iter/sec",
            "range": "stddev: 0.000014991088279248933",
            "extra": "mean: 96.78981741106406 usec\nrounds: 11441"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "66cfa97fee192cee105a1a8a2cce3ef6d5be2175",
          "message": "fix: check what a host target serves so certs issue reinstalls a recreated vm (merges PR #1844, addresses #1841)\n\n* fix: check what a host target serves so certs issue reinstalls a recreated vm\n\nThe host provider did not implement ChecksServedCertificate, so certs issue\ntrusted the recorded install state and skipped a certificate as installed\nafter its target VM was recreated. Add serves_certificate to the host\nprovider: it fetches the served certificate (through the jump host when one\nis set) and compares its SHA-256. A mismatch makes issue and renew install\nthe stored certificate again without a new ACME order.\n\nAddresses #1841\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\n* fix: treat a refused verify port as not serving the certificate\n\nOn a recreated VM the service never started because its certificate files\nare missing, so nothing listens on the verify port and the probe raised and\nwas skipped. A refused connection (or, through a jump host, openssl finding\nno certificate) now counts as not served, so certs issue installs the stored\ncertificate. Timeouts and unreachable hosts stay unknown and are skipped.\n\nAddresses #1841\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-08T12:42:01Z",
          "tree_id": "54bf8e5a82d0e597d726db81c0b1efa1d23ce4d6",
          "url": "https://github.com/endavis/infrafoundry/commit/66cfa97fee192cee105a1a8a2cce3ef6d5be2175"
        },
        "date": 1796733772605,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 64.88666263841974,
            "unit": "iter/sec",
            "range": "stddev: 0.00036138017589889876",
            "extra": "mean: 15.411487651514605 msec\nrounds: 66"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10652.562473338428,
            "unit": "iter/sec",
            "range": "stddev: 0.000007676199872305412",
            "extra": "mean: 93.87412676553943 usec\nrounds: 11328"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "5e11221a019320e605d548b111137a86f9ef4f59",
          "message": "fix: validate aws iam tag values before apply (merges PR #1845, addresses #1821)\n\nIamValidator now checks an iam_user description (rendered as the\nDescription tag) and every tag key and value against IAM's allowed\ncharacters and length limits (keys 128, values 256), so a bad value\nfails at validation instead of at terraform apply.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-08T13:41:58Z",
          "tree_id": "8820b357b42f591c7dc8319caa8a392ae6a94ea3",
          "url": "https://github.com/endavis/infrafoundry/commit/5e11221a019320e605d548b111137a86f9ef4f59"
        },
        "date": 1796737361039,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 60.04926844775663,
            "unit": "iter/sec",
            "range": "stddev: 0.0013023462269047446",
            "extra": "mean: 16.652992215384078 msec\nrounds: 65"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9590.931773733104,
            "unit": "iter/sec",
            "range": "stddev: 0.000012157737650447019",
            "extra": "mean: 104.26515625298494 usec\nrounds: 10515"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "d7d78c3007e4205e17020348776429de1113dc12",
          "message": "fix: resolve {{ secrets.xxx }} in handler env through the environment loader (merges PR #1846, addresses #1835)\n\nA script handler's env values using {{ secrets.<path> }} were only resolved when a\nsecret_resolver was set, which no production bus ever has, so scripts received the\nliteral template. Resolve them against the environment's secrets through the bus's\nenv_config_loader. A path that cannot be resolved now fails the handler naming the\nenv key and path, never a value, instead of silently giving an empty string.\n\nAddresses #1835\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-08T13:47:17Z",
          "tree_id": "62da15c304684852b5046390d6244898802d15ae",
          "url": "https://github.com/endavis/infrafoundry/commit/d7d78c3007e4205e17020348776429de1113dc12"
        },
        "date": 1796737687811,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 46.19680358425951,
            "unit": "iter/sec",
            "range": "stddev: 0.00035853593128619876",
            "extra": "mean: 21.64651929166646 msec\nrounds: 48"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 5959.267668763227,
            "unit": "iter/sec",
            "range": "stddev: 0.000021683205360563087",
            "extra": "mean: 167.8058539376765 usec\nrounds: 6552"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "ebd3ab22cd5d8eb58e4a1e1d9a48e986d36bcfcf",
          "message": "fix: use declared replicas when a restore reruns after a failed one (merges PR #1847, addresses #1774)\n\nA failed restore leaves the workload at 0 replicas and the backup CronJob\nsuspended. A rerun took that stopped state as the original and put it back,\nso the workload stayed down while the command reported it running.\n\nThe restore spec now carries the declared replicas and suspend. When a rerun\nfinds 0 replicas with the CronJob suspended, it scales back to the declared\nvalues and says so. The final message reports \"running again\" only when the\nworkload was scaled to more than 0 replicas.\n\nAddresses #1774\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-08T14:00:31Z",
          "tree_id": "52cd892179fcceeb7615d29ab6c22073fee167d1",
          "url": "https://github.com/endavis/infrafoundry/commit/ebd3ab22cd5d8eb58e4a1e1d9a48e986d36bcfcf"
        },
        "date": 1796738479255,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 89.09235325793236,
            "unit": "iter/sec",
            "range": "stddev: 0.00033791871391738526",
            "extra": "mean: 11.224307849461422 msec\nrounds: 93"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 11403.164468504297,
            "unit": "iter/sec",
            "range": "stddev: 0.00003009160712199624",
            "extra": "mean: 87.69495544521997 usec\nrounds: 13287"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "fbd4ae7e6aff9d548b03d53a327f686c0082c9a0",
          "message": "feat: fetch a k3s cluster's kubeconfig on a controller that does not have it (merges PR #1850, addresses #1848)\n\n* feat: fetch a k3s cluster's kubeconfig on a controller that does not have it\n\nAdd a k3s-kubeconfig-fetch before_plan and before_apply handler to both the\nproxmox and oci variants of the k3s-cluster blueprint. When the kubeconfig at\nthe configured path is missing (or kubeconfig_refresh is true), it reads the\nserver node's kubeconfig over the pinned SSH channel, through the jump host\nwhen one is set, rewrites the server address as the install step does and\ninstalls it atomically with mode 0600. An existing file is left alone.\n\nAddresses #1848\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\n* test: assert exact values in the kubeconfig fetch tests\n\nMatch the jump host as an ssh argument and the rewritten server as the parsed\nkubeconfig's URL instead of substring checks, which CodeQL flags as incomplete\nURL sanitization.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\n* test: check the jump host by position in the kubeconfig fetch test\n\nCodeQL still read a list membership check as URL substring sanitization.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-08T15:14:41Z",
          "tree_id": "0edd78878586b57c76add92cb66585e08432e1be",
          "url": "https://github.com/endavis/infrafoundry/commit/fbd4ae7e6aff9d548b03d53a327f686c0082c9a0"
        },
        "date": 1796742925738,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 45.217098821803326,
            "unit": "iter/sec",
            "range": "stddev: 0.002026882720582413",
            "extra": "mean: 22.11552766666684 msec\nrounds: 48"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6291.610962019449,
            "unit": "iter/sec",
            "range": "stddev: 0.00000979595434373867",
            "extra": "mean: 158.9418045770308 usec\nrounds: 6642"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "c90bd9305116bf82d1a63f02e5f614e9e0c8c7b5",
          "message": "feat: record openwrt device ssh host keys in the config repo (merges PR #1851, addresses #1849)\n\nfoundry secrets host-keys now also scans each declared OpenWrt device and\nrecords its ed25519 host key in the environment secrets.yaml. When a key is\nrecorded, Ansible, the doctor probe, Tailscale, the firmware probe and the\ncertificate install verify the device strictly against it. Devices with no\nrecorded key keep using the controller's own known_hosts.\n\nAdds ADR-0050. Addresses #1849.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-08T15:43:11Z",
          "tree_id": "90a7adddc410d3aaed447ebfc89bda642daeb78d",
          "url": "https://github.com/endavis/infrafoundry/commit/c90bd9305116bf82d1a63f02e5f614e9e0c8c7b5"
        },
        "date": 1796744633699,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 46.748840310771605,
            "unit": "iter/sec",
            "range": "stddev: 0.00025614835958580947",
            "extra": "mean: 21.390904958332957 msec\nrounds: 48"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6169.883766271577,
            "unit": "iter/sec",
            "range": "stddev: 0.000026752624943158902",
            "extra": "mean: 162.07760759880472 usec\nrounds: 6580"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "dedb495ab2c10b1ef87ab5293b1fc45219ef5ab5",
          "message": "feat: resolve secret:// uris in package variables (merges PR #1853, addresses #1852)\n\nA package variable whose whole value is a secret://<backend>/<key> URI, in\nsecrets.yaml or infrafoundry.yml, is resolved when a script handler runs,\nthrough the same resolver and backends as the other bridges. The value\nreaches INFRAFOUNDRY_VAR_*, INFRAFOUNDRY_PACKAGE_VARS and the jumphost stdin\nJSON. Packages without such variables never load the environment or start bw.\nResource templates keep rendering the URI, so no vault value is written to\ngenerated/ and existing VMs' user-data is unchanged. infra plan checks each\nURI offline and warns when one is embedded in a larger template string.\n\nThe #1834 test that pinned package variables as unresolved now expects the\nresolved value, as this feature intends.\n\nAddresses #1852\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-08T19:55:20Z",
          "tree_id": "5b4a279c6fe49a3c9b8bb26d252158222e5d09a8",
          "url": "https://github.com/endavis/infrafoundry/commit/dedb495ab2c10b1ef87ab5293b1fc45219ef5ab5"
        },
        "date": 1796759761508,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 89.84509539520371,
            "unit": "iter/sec",
            "range": "stddev: 0.00013396197773711183",
            "extra": "mean: 11.13026810869616 msec\nrounds: 92"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13656.778587992514,
            "unit": "iter/sec",
            "range": "stddev: 0.000008027752550523862",
            "extra": "mean: 73.22371037626931 usec\nrounds: 14909"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "1b0e76e4f03123c9d51990c24f8d863089202249",
          "message": "feat: add an onboot input to the opnsense-vm, routeros-chr, openwrt-vm and ontap-cluster blueprints (merges PR #1855, addresses #1854)\n\nEach blueprint gets an onboot input (default false) rendered on every VM it\ncreates, both nodes for ontap-cluster.\n\nThese VMs render through ova_vms.tf.j2, where onboot was a replace trigger, so\nturning it on rebuilt the VM. The VM now ignores its own trigger map and is\nreplaced through a new ova_vm_spec_<name> resource holding every trigger but\nonboot; a new ova_vm_onboot_<name> resource applies onboot with qm set. A new\nProviderBase.get_helper_terraform_name_prefixes hook keeps both helpers out of\nprimary outcomes, lifecycle handlers and package create events.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-08T20:47:15Z",
          "tree_id": "684bfaa0bb360bbf823741f51d1e0c6deb75b6e5",
          "url": "https://github.com/endavis/infrafoundry/commit/1b0e76e4f03123c9d51990c24f8d863089202249"
        },
        "date": 1796762874270,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 90.55239071830886,
            "unit": "iter/sec",
            "range": "stddev: 0.001384872458981656",
            "extra": "mean: 11.043330740000101 msec\nrounds: 100"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13473.960666275207,
            "unit": "iter/sec",
            "range": "stddev: 0.000008233413358601887",
            "extra": "mean: 74.21722719608056 usec\nrounds: 14230"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "f097308e9cedcbad4273ab2d406e28149eb5ed8f",
          "message": "fix: refuse a host key that changes between two scans (merges PR #1858, addresses #1857)\n\nfix: record a host key only when two scans agree\n\nscan_public_key now scans twice, a few seconds apart, and returns the key only\nwhen both scans match. A device still booting (e.g. an OpenWrt device after a\nreset) can present a temporary host key; a differing pair now fails with a\nmessage to retry once the device has settled instead of recording it.\n\nAddresses #1857\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-08T21:23:07Z",
          "tree_id": "a1ca1b90c23b88a6b3f799c7d6add88d344825f5",
          "url": "https://github.com/endavis/infrafoundry/commit/f097308e9cedcbad4273ab2d406e28149eb5ed8f"
        },
        "date": 1796765032648,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 51.32661531115113,
            "unit": "iter/sec",
            "range": "stddev: 0.001069572960470515",
            "extra": "mean: 19.483069240740324 msec\nrounds: 54"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7885.211863213731,
            "unit": "iter/sec",
            "range": "stddev: 0.000020725555873396943",
            "extra": "mean: 126.81967426458415 usec\nrounds: 8906"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "df92c97374c4f9af417089f9dfbec0eac39606d2",
          "message": "fix: match terraform names to resources by known template prefixes only (merges PR #1859, addresses #1856)\n\nfix: match terraform names only by known template prefixes\n\nThe runner tied a terraform resource to an InfraFoundry resource when\nits name equalled the resource name or ended with \"_<name>\". A scoped\nrun of \"test\" therefore also selected \"fw-test\". Only the template\nprefixes the providers use (ova_vm_, ova_vm_spec_, ova_vm_onboot_,\novf_, template_, template_build_, template_customize_, cloud_image_,\ncloud_init_user_data_) now count, in both _name_matches_tf_name and\n_resolve_resource_name.\n\ntest_no_false_suffix_match now expects [] as its docstring says.\n\nAddresses #1856\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-08T21:31:19Z",
          "tree_id": "99facab3561c222046c0f695a917f4b48d888800",
          "url": "https://github.com/endavis/infrafoundry/commit/df92c97374c4f9af417089f9dfbec0eac39606d2"
        },
        "date": 1796765524097,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 65.24292782013659,
            "unit": "iter/sec",
            "range": "stddev: 0.0008423707754981471",
            "extra": "mean: 15.327331764705994 msec\nrounds: 68"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10249.943994022218,
            "unit": "iter/sec",
            "range": "stddev: 0.000011956567994339176",
            "extra": "mean: 97.56150868562807 usec\nrounds: 11168"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "a8a8748a1035073c6d47ffc826aeb4ae15c14085",
          "message": "fix: move only the package's own state addresses and refuse remote-backed state (merges PR #1861, addresses #1860)\n\nPackageMover matched state addresses with the generic `_<name>` suffix rule\nthat TerraformRunner no longer uses, so moving package `test` also took\n`ova_vm_fw_test`. It now uses TerraformRunner._has_template_prefix.\n\nIt also only looked at provider directories with a local terraform.tfstate.\nAfter `state backend migrate` that file is gone, so a remote-backed package\nmoved config-only and left its resources in the source env's state, where the\nnext apply would destroy them. Remote-backed directories are now scanned, and\nmove-package refuses when the package has addresses in remote state or a\nremote-backed directory is not initialised (#1860).\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-08T21:53:11Z",
          "tree_id": "9e705ed3c052a72030e2dc92b672c54474c0bf14",
          "url": "https://github.com/endavis/infrafoundry/commit/a8a8748a1035073c6d47ffc826aeb4ae15c14085"
        },
        "date": 1796766838574,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 94.72413130163947,
            "unit": "iter/sec",
            "range": "stddev: 0.0017766307901424926",
            "extra": "mean: 10.556971980197954 msec\nrounds: 101"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13618.921928256776,
            "unit": "iter/sec",
            "range": "stddev: 0.000013107527064627477",
            "extra": "mean: 73.42725108991063 usec\nrounds: 14680"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "5b373555932bfdf2bafe68b084d43b4fa027e857",
          "message": "feat: resolve secret uris in webhook handler url and headers (merges PR #1863, addresses #1836)\n\n* feat: resolve secret uris in webhook handler url and headers\n\nA webhook handler's url and header values that are whole secret://\nURIs are now resolved when the handler runs, through the same\nenvironment secret lookup the script handler's env block uses. The\nlookup moves to a shared module. An unresolvable URI fails the handler\nnaming the field and URI, never a value, and no request is sent. A url\nthat came from a secret is redacted to scheme and host in error reasons.\n\nAddresses #1836\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\n* test: assert the redacted webhook error reason exactly (#1836)\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-09T10:28:43Z",
          "tree_id": "9430eddf433c81f07035893438431a5cf842d7c7",
          "url": "https://github.com/endavis/infrafoundry/commit/5b373555932bfdf2bafe68b084d43b4fa027e857"
        },
        "date": 1796812168378,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 63.125860003651475,
            "unit": "iter/sec",
            "range": "stddev: 0.0003318764892420937",
            "extra": "mean: 15.841368338461539 msec\nrounds: 65"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10327.844639538744,
            "unit": "iter/sec",
            "range": "stddev: 0.000015129317384071624",
            "extra": "mean: 96.82562382586937 usec\nrounds: 11072"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "e3069de48eef4f17ee94b407c6e7ce14bef1d0b5",
          "message": "feat: move a package's state between remote backends in move-package (merges PR #1864, addresses #1862)\n\nPull both states, move the package's addresses with terraform state mv\non local copies, then push the target followed by the source. Local to\nremote, remote to local and remote to remote moves work; a failure after\nthe first push restores both states. --dry-run lists the remote moves\nper provider and backend location without pushing. An uninitialised\nbackend is still refused.\n\nAddresses #1862\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-09T11:18:47Z",
          "tree_id": "8d739acdb573e17c1401a696e7ff0d5fcd1ec0d5",
          "url": "https://github.com/endavis/infrafoundry/commit/e3069de48eef4f17ee94b407c6e7ce14bef1d0b5"
        },
        "date": 1796815168445,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 84.74791260902197,
            "unit": "iter/sec",
            "range": "stddev: 0.0008677119386416169",
            "extra": "mean: 11.799700655913778 msec\nrounds: 93"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12726.505294373506,
            "unit": "iter/sec",
            "range": "stddev: 0.000004771495303857754",
            "extra": "mean: 78.57616658063297 usec\nrounds: 13561"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "e041a889a3033e92c765e5440e97ecbf60e1c8fe",
          "message": "fix: warn when a provider's derived remote state would be left behind (merges PR #1866, addresses #1865)\n\nfix: warn when a provider's derived remote state would be left behind (#1865)\n\nWhen an environment's backend peer set shrinks to one provider, or\nbare_key_provider newly pins a provider, that provider resolves back to the\nbare configured location while its recorded state sits at its derived one.\nOnly the bare-to-derived direction was warned, so the next plan silently ran\nagainst an empty or different state.\n\nleft_behind_warning now covers both directions. The derived-to-bare warning\nnames both locations and gives the exact {provider} placeholder that keeps the\nderived location, or `terraform init -migrate-state`. assign_backend_peers\nreturns every peer's location so the orchestrator can check each one. ADR-0025\nand the state-management docs describe the reverse warning and why a sticky\nlocation was rejected.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-09T13:25:34Z",
          "tree_id": "a8605a89d43557af3a1c91d7a3f5cb8f72c61a13",
          "url": "https://github.com/endavis/infrafoundry/commit/e041a889a3033e92c765e5440e97ecbf60e1c8fe"
        },
        "date": 1796822791001,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 93.06257366921305,
            "unit": "iter/sec",
            "range": "stddev: 0.0007678796969829774",
            "extra": "mean: 10.74545824999916 msec\nrounds: 100"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12379.532404988811,
            "unit": "iter/sec",
            "range": "stddev: 0.000010732656980270912",
            "extra": "mean: 80.77849528444315 usec\nrounds: 14208"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "b7f67bc880c7fb7af6c064d0251337dbd02134fb",
          "message": "feat: store generated certificates and acme account keys in a secret backend (merges PR #1870, addresses #1867)\n\nfeat: store generated certificates and acme account keys in a secret backend (#1867)\n\nA per-environment `secret_store: {backend: sops|bitwarden, item_prefix}` setting\nchooses where `certs issue` and `certs renew` keep certificates and ACME account\nkeys. The default stays SOPS.\n\n- The Bitwarden backend can write: write_item creates or edits one secure-note\n  item per entry in the configured organization and collection, passing values\n  only on stdin (bw encode, then create/edit), and reads the item back before\n  returning. secret:// resolution stays read-only.\n- core/generated_secrets.py adds a store interface with a SOPS store (the\n  previous logic) and a backend store, one item per certificate and per ACME\n  directory.\n- ConfigManager overlays vault entries onto package_secrets at load, so every\n  existing reader sees them; the vault entry wins and SOPS is the fallback.\n- CertificateService writes through the store before installing, so a failed\n  write installs nothing and reports the certificate as failed.\n- ADR-0051, with amendments to ADR-0034 and ADR-0040, and docs for the setting,\n  the item layout and the migration steps.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-09T14:16:43Z",
          "tree_id": "501f94a47eb7c0cc4d786e91fbff09ea79fc0368",
          "url": "https://github.com/endavis/infrafoundry/commit/b7f67bc880c7fb7af6c064d0251337dbd02134fb"
        },
        "date": 1796825851544,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 82.59826826511606,
            "unit": "iter/sec",
            "range": "stddev: 0.0002023175070859425",
            "extra": "mean: 12.1067913529409 msec\nrounds: 85"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12830.673868957334,
            "unit": "iter/sec",
            "range": "stddev: 0.000007474427087814524",
            "extra": "mean: 77.93822913848746 usec\nrounds: 14057"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "2b6aa739c49f0d215fb5277cdbde30970247822e",
          "message": "feat: store generated ssh host keys in the secret backend (merges PR #1871, addresses #1868)\n\nWith secret_store set to bitwarden, secrets host-keys writes VM key\npairs and OpenWrt device public keys to vault items\n(<prefix><env>/ssh-host-key/<vm>, .../ssh-host-key/openwrt/<device>)\ninstead of SOPS. The private key is a hidden field and the write is\nread back; a failed write records nothing.\n\nReads overlay vault items over SOPS: package host keys at package load,\nbefore ssh_known_hosts, dropbear variables and event env values are\nderived, and OpenWrt device keys when settings and validation load\nthem. SOPS stays the fallback and the default is unchanged. With the\nvault store the command refuses candidates whose names collide across\npackages, since vault items are keyed per environment.\n\nAddresses #1868\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-09T14:53:18Z",
          "tree_id": "327da8d196e928c0c21aa5e41679f23c902ae754",
          "url": "https://github.com/endavis/infrafoundry/commit/2b6aa739c49f0d215fb5277cdbde30970247822e"
        },
        "date": 1796828041427,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 80.99832461015737,
            "unit": "iter/sec",
            "range": "stddev: 0.00038641099127409765",
            "extra": "mean: 12.34593437349441 msec\nrounds: 83"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 11278.618811379516,
            "unit": "iter/sec",
            "range": "stddev: 0.000004555190883252611",
            "extra": "mean: 88.66333872291649 usec\nrounds: 12122"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "1aa5c5feeee58752c38fca0489ac7d0d8ca8c545",
          "message": "feat: add secrets migrate to move generated secrets from sops to the secret backend (merges PR #1872, addresses #1869)\n\nfoundry secrets migrate --env <env> [--dry-run] moves the ACME\ncertificates, ACME accounts, VM host keys and OpenWrt device keys still\nin SOPS into the configured secret_store. Each entry is written with the\nwriters' item layout and field encoding, read back and compared, and\nonly then removed with sops unset (atomic, via a temp copy). Nothing is\nreissued.\n\nA failed write, read-back or unset leaves the SOPS entry and is\nreported. An existing equal vault item only removes the SOPS entry; a\ndifferent one is reported as a conflict and left alone. Names found in\nmore than one package are refused, since vault items are per\nenvironment. --dry-run reads only. The command refuses when secret_store\nis unset or sops, and prints no secret values.\n\nAddresses #1869\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-09T15:19:01Z",
          "tree_id": "8ec484e1285885e80d5279f8bef0241d70047f2e",
          "url": "https://github.com/endavis/infrafoundry/commit/1aa5c5feeee58752c38fca0489ac7d0d8ca8c545"
        },
        "date": 1796829598903,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 84.84155026010673,
            "unit": "iter/sec",
            "range": "stddev: 0.00008010102157462449",
            "extra": "mean: 11.786677599999125 msec\nrounds: 85"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12916.98487228939,
            "unit": "iter/sec",
            "range": "stddev: 0.000007642518493459541",
            "extra": "mean: 77.41744763867338 usec\nrounds: 14018"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "b02b89904ae580740ccd6d6c15d56aa03b591799",
          "message": "feat: add a read-only health check engine with a connectivity check (merges PR #1873, addresses #1755)\n\nfoundry health check --env <env> [--checks ...] [--json] runs pluggable\nread-only checks and records one result per target in a new\nhealth_check_results state table; foundry health status shows the latest\nresults and, with --history N, recent history. check exits 1 on a\nfailure.\n\nThe connectivity check reuses the #1753 TCP probe for providers with a\nreachability endpoint (a transient device offline is stored as offline,\nexpected, not a failure) and otherwise classifies the provider's infra\ndoctor connectivity report into ok, offline, auth_failed,\nhost_key_changed or error. ConnectivityValidator now tags its 401/403,\ntimeout and connection errors with a health_status hint. Messages are\nscrubbed of secret values and URL credentials before they are printed\nor stored.\n\nThe table is created by StateManager.initialize() on SQLite and\nPostgreSQL. A run takes no lock; checks that declare needs_lock are\nskipped with a note while an apply holds the environment lock.\nADR-0052 records the storage, status vocabulary and read-only rule.\n\nAddresses #1755\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-09T19:25:00Z",
          "tree_id": "26f6c2805d73844a71eadba7f3b0352a45e1dbd5",
          "url": "https://github.com/endavis/infrafoundry/commit/b02b89904ae580740ccd6d6c15d56aa03b591799"
        },
        "date": 1796844352157,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 64.446827747986,
            "unit": "iter/sec",
            "range": "stddev: 0.0006352338261255467",
            "extra": "mean: 15.516667537313355 msec\nrounds: 67"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10215.409607595215,
            "unit": "iter/sec",
            "range": "stddev: 0.000013192260315097752",
            "extra": "mean: 97.89132677132147 usec\nrounds: 11277"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "ad4a9de656b1d0feefed320cad22e32f042cc4bf",
          "message": "feat: include health check results in state prune and rename-env (merges PR #1875, addresses #1874)\n\nstate prune --env deletes and counts the environment's\nhealth_check_results rows, engine crash rows included; state prune\n--provider deletes the rows whose provider matches a given id exactly,\nthe same rule as for resources. state rename-env rewrites environment\non the health rows, and health rows under the new name now count as\nstate rows for its existing refusal. The audit trail is still kept.\n\nExisting tests that assert the exact table counts gain the new table's\nexpected count of 0.\n\nAddresses #1874\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-09T22:10:39Z",
          "tree_id": "f0248c494be80188a18bef7220a76a8609378aae",
          "url": "https://github.com/endavis/infrafoundry/commit/ad4a9de656b1d0feefed320cad22e32f042cc4bf"
        },
        "date": 1796854286066,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 66.46966519573628,
            "unit": "iter/sec",
            "range": "stddev: 0.0002516890479596009",
            "extra": "mean: 15.04445670149314 msec\nrounds: 67"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10476.432238978221,
            "unit": "iter/sec",
            "range": "stddev: 0.000007393335974867939",
            "extra": "mean: 95.4523426667561 usec\nrounds: 11107"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "915b4d281242ef37105815b89d3ca80320cbb76d",
          "message": "fix: add opt-in cloud-init network config matched by mac for proxmox vms (merges PR #1878, addresses #1876)\n\nProxmox generates the cloud-init network config from ipconfig and\nrenames NIC 0 to eth0. On an image whose initramfs already brought the\nNIC up (Ubuntu 26.04) the rename fails, netplan ignores the config and\nwait-online times out.\n\nA VM with cloud_init_network: true now gets its own NoCloud network\nconfig: NIC 0 matched by MAC, no set-name, DHCP or a static ip=...\naddress, nameservers from cloud_init_dns. It is uploaded next to the\nuser-data snippet and passed as initialization.network_data_file_id,\nwhich is ignored in lifecycle so an existing VM is not replaced. An\nopted-in VM that cannot get the config keeps the Proxmox one and the\nvalidator warns with the reason. VMs without the key render unchanged.\n\nAddresses #1876\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-10T12:42:51Z",
          "tree_id": "a7f5feaf33a57ac7f268970b696dc4c3c3d6271f",
          "url": "https://github.com/endavis/infrafoundry/commit/915b4d281242ef37105815b89d3ca80320cbb76d"
        },
        "date": 1796906615458,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 57.00934890611862,
            "unit": "iter/sec",
            "range": "stddev: 0.0001873435967598354",
            "extra": "mean: 17.540982649122544 msec\nrounds: 57"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 8581.338898575075,
            "unit": "iter/sec",
            "range": "stddev: 0.000012084535091804812",
            "extra": "mean: 116.53193188373545 usec\nrounds: 9014"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "4296d61c414e490a027696ecf0f6a65ac33e0260",
          "message": "fix: label the opnsense delete-pass progress line and skip it when empty (merges PR #1879, addresses #1877)\n\nWhen deletes are split out, opnsense_direct applies in a delete pass and\na forward pass, and both printed the same \"applied N adds, N updates, N\ndeletes\" line. The delete pass always showed 0 adds and 0 updates, which\nread as the planned change not being applied.\n\nThe delete pass now prints \"deleted N (delete pass)\", only when it\ndeleted something. Forward-pass and single-pass lines are unchanged.\n\nAddresses #1877\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-10T13:31:16Z",
          "tree_id": "67630b3ede2d13def8d722b23a90583356964a6f",
          "url": "https://github.com/endavis/infrafoundry/commit/4296d61c414e490a027696ecf0f6a65ac33e0260"
        },
        "date": 1796909515352,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 85.59618690613955,
            "unit": "iter/sec",
            "range": "stddev: 0.0007314831439334585",
            "extra": "mean: 11.682763405063236 msec\nrounds: 79"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13815.33849112426,
            "unit": "iter/sec",
            "range": "stddev: 0.00000686331550718757",
            "extra": "mean: 72.38331515673362 usec\nrounds: 15056"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "b0aeffb3393c1d7711b2f2ab023132986b4d39e7",
          "message": "feat: add config set and secrets set commands with validation and git commit (merges PR #1881, addresses #1880)\n\nAdd a core config-edit layer (core/config_edit) and two commands on top:\n\n- foundry config set --env <env> <file> <key.path> <value> sets one\n  value in a plain YAML file. Only the value's text is replaced, so\n  comments, key order and quoting are kept.\n- foundry secrets set --env <env> <file> <key.path> sets one value in a\n  SOPS file through sops set --value-stdin. The value comes from a\n  hidden prompt or stdin, never an argument, and is never printed or\n  written to disk in plaintext.\n\nBoth resolve the file inside the environment directory, refuse a\nplain/SOPS mismatch and a dirty file, run the offline validators, restore\nthe file on a validation or commit failure, and commit only that file\nwith the editor's git identity. Nothing is pushed. --dry-run and\n--no-commit are supported.\n\nThe one-key sops set/unset code moves to core/sops_edit.py and the\ncertificate and SSH host-key stores use it. ADR-0053 records the single\nwrite path, which the planned web editor will reuse.\n\nAddresses #1880\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-10T14:21:57Z",
          "tree_id": "58c58569d2547d0e6517a40af7c08b038960a3c7",
          "url": "https://github.com/endavis/infrafoundry/commit/b0aeffb3393c1d7711b2f2ab023132986b4d39e7"
        },
        "date": 1796912567471,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 44.70242248390856,
            "unit": "iter/sec",
            "range": "stddev: 0.0017945249680426767",
            "extra": "mean: 22.370152319149323 msec\nrounds: 47"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6276.454830489017,
            "unit": "iter/sec",
            "range": "stddev: 0.000010783903771515293",
            "extra": "mean: 159.32561087547685 usec\nrounds: 6602"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "ac1e5e8b1f263ed9bbf4e6d071dabf24bc969672",
          "message": "feat: let secrets set write one field of a secret-backend reference (merges PR #1886, addresses #1882)\n\nfoundry secrets set --env <env> secret://<backend>/<item>/<field> sets\none field of an existing item in a writable secret backend (Bitwarden or\nVaultwarden today). The value comes from a hidden prompt or stdin, is\nnever printed, and is read back and compared after the write. Nothing is\ncommitted: the config repository is unchanged and the backend's item\nhistory is the record.\n\nBitwardenSecretBackend gains update_field and describe_field:\npassword, username and notes update the login and notes values that\nget_secret reads; a custom field keeps its type and a new one is added\nhidden; uri, totp and SSH-key fields are refused; a missing item is an\nerror and nothing is created. set_secret and write_item are unchanged.\n\nAn unconfigured or read-only backend is refused before a value is read.\nA reference that no config in the environment uses prints a warning.\n--dry-run reads no value, reports whether the item and field exist and\nrefuses what a real write would refuse. The SOPS form of the command is\nunchanged. ADR-0053 now records this second write target.\n\nAddresses #1882\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-10T15:13:02Z",
          "tree_id": "82cf2aa58f0f3d4bffd4ccea484dc6300bb6f998",
          "url": "https://github.com/endavis/infrafoundry/commit/ac1e5e8b1f263ed9bbf4e6d071dabf24bc969672"
        },
        "date": 1796915639733,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 73.65224225900852,
            "unit": "iter/sec",
            "range": "stddev: 0.00034090997986618095",
            "extra": "mean: 13.57731915999731 msec\nrounds: 75"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 11501.281289781278,
            "unit": "iter/sec",
            "range": "stddev: 0.000005003905044396353",
            "extra": "mean: 86.94683442691603 usec\nrounds: 12345"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "9e6d7220a9f9969759148d10a0a674799a7788a5",
          "message": "refactor: remove the unreachable aws, azure and file secret mechanisms (merges PR #1887, addresses #1883)\n\nNo configuration, CLI command or loader could select the AWS Secrets\nManager or Azure Key Vault secret providers, or the file secret\nbackend: the package only ever imports SopsSecretProvider, and the\nenvironment's resolver never configures the file backend. They made the\nsecrets model look larger than it is and carried three runtime\ndependencies used nowhere else.\n\nRemove both providers, the file backend with its entry point, export\nand tests, their documentation pages and nav entries, and the boto3,\nazure-identity and azure-keyvault-secrets dependencies plus the dev\ndependency types-boto3. uv.lock only loses those packages and the ones\nthey alone pulled in; no other version changes. The architecture page\nrecords the removal, and the plugin design docs note the shipped\nbackends are env, env_secrets and bitwarden.\n\nAddresses #1883\n\nBREAKING CHANGE: AWSSecretsManagerProvider\n(infrafoundry.core.secrets.providers.aws), AzureKeyVaultProvider\n(infrafoundry.core.secrets.providers.azure) and FileSecretBackend\n(infrafoundry.secrets.backends.file, secret://file) are removed, along\nwith the boto3, azure-identity and azure-keyvault-secrets dependencies.\nUse SOPS files or secret://bitwarden instead.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-10T16:09:20Z",
          "tree_id": "00b3e81c7624de1ef4d0c095a36d50964e8bb446",
          "url": "https://github.com/endavis/infrafoundry/commit/9e6d7220a9f9969759148d10a0a674799a7788a5"
        },
        "date": 1796919013425,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 45.90790314552406,
            "unit": "iter/sec",
            "range": "stddev: 0.00027832082691428404",
            "extra": "mean: 21.782741782609566 msec\nrounds: 46"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6161.6082154681235,
            "unit": "iter/sec",
            "range": "stddev: 0.000015740651693265214",
            "extra": "mean: 162.2952912665879 usec\nrounds: 6561"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "8728d78339f83c252eb432d36a4237b846eccfd7",
          "message": "feat: add secret://sops/ as the name for env_secrets and deprecate the old prefix (merges PR #1888, addresses #1884)\n\n* feat: add secret://sops/ as the name for env_secrets and deprecate the old prefix\n\nRegister a sops secret backend that behaves exactly like env_secrets and\naccept both prefixes wherever env_secrets was accepted (bootstrap\ncredentials, resolver, validators, OPNsense and provider settings).\nURIs InfraFoundry generates or suggests now use secret://sops/. config\ndoctor warns once per file (plain or SOPS-encrypted) that still uses\nsecret://env_secrets/, reporting the path and count only.\n\nAddresses #1884\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\n* test: cover secret://sops/ in every path that accepts env_secrets\n\nSettings resolution, package variables, terraform secret variables and\nthe infra doctor secret sources, and OPNsense secret resolution each get\na test parametrized over secret://sops/ and secret://env_secrets/, so the\nalias and the new name are proven to behave the same.\n\nAddresses #1884\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-10T17:01:03Z",
          "tree_id": "4513b19227fc05ae299f856421f91ac19392401f",
          "url": "https://github.com/endavis/infrafoundry/commit/8728d78339f83c252eb432d36a4237b846eccfd7"
        },
        "date": 1796922112343,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 50.896242004912075,
            "unit": "iter/sec",
            "range": "stddev: 0.0005900983327859405",
            "extra": "mean: 19.647816039217364 msec\nrounds: 51"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 7882.505510793411,
            "unit": "iter/sec",
            "range": "stddev: 0.000013188071121746323",
            "extra": "mean: 126.8632160967998 usec\nrounds: 8598"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "0b054e11cbf4e24b676205a99e2d1960c6ead69c",
          "message": "docs: add a where secrets live page with the two-store model (merges PR #1889, addresses #1885)\n\n* docs: add a where secrets live page with the two-store model\n\nAdd docs/configuration/where-secrets-live.md as the first Secret Providers\nentry: the two stores, the three secret:// pointers, a decision table, the\nbootstrap chain and the change commands. Link it from the Vaultwarden,\nsettings structure and secrets architecture pages.\n\nAddresses #1885\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\n* docs: describe env_secrets as the deprecated alias of sops\n\nThe sops prefix is now in main, so the where-secrets-live page no longer\nsays the old spelling is the only one the code accepts, and the vault page\nlists sops as the backend package variables allow.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-10T18:01:49Z",
          "tree_id": "a5e20f898da6d5ff6a027a7bd9ddc51139aa5e40",
          "url": "https://github.com/endavis/infrafoundry/commit/0b054e11cbf4e24b676205a99e2d1960c6ead69c"
        },
        "date": 1796925757436,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 55.446198654905366,
            "unit": "iter/sec",
            "range": "stddev: 0.00020967726330372178",
            "extra": "mean: 18.035501517857963 msec\nrounds: 56"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 8548.239085964899,
            "unit": "iter/sec",
            "range": "stddev: 0.000006292422535437157",
            "extra": "mean: 116.98315757708163 usec\nrounds: 8948"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "294bcb74b0bb04b112dd01bf1880972f7ead519c",
          "message": "fix: treat the tenancy ocid as the root compartment in the oci doctor (merges PR #1891, addresses #1890)\n\nThe compartment list the validator fetches holds only the tenancy's child\ncompartments, so a compartment_ocid set to the tenancy (the root\ncompartment) was reported as not found. The tenancy OCID now reaches the\nvalidator context and counts as an existing compartment.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-10T19:08:17Z",
          "tree_id": "defbb33c608a55239b92d1ce12116cb4077f9432",
          "url": "https://github.com/endavis/infrafoundry/commit/294bcb74b0bb04b112dd01bf1880972f7ead519c"
        },
        "date": 1796929743199,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 82.96911997212283,
            "unit": "iter/sec",
            "range": "stddev: 0.0005602804531202215",
            "extra": "mean: 12.05267695181044 msec\nrounds: 83"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12538.170451195,
            "unit": "iter/sec",
            "range": "stddev: 0.000010437687743153024",
            "extra": "mean: 79.75645281682154 usec\nrounds: 14041"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "1c5647e9425785d40bfbb89cdfc8e84bf4aeb0f1",
          "message": "fix: skip the literal crt warning for a trust ca without a private key (merges PR #1893, addresses #1892)\n\nA CA with no private key in the config, such as an imported third-party\nroot, holds only public material, so its literal crt no longer raises a\nwarning. The literal-prv error, the PEM check and the crt/csr warning for\na CA with a key and for every certificate are unchanged.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-10T19:26:52Z",
          "tree_id": "f5b4c3e79b8dd8a9c8ab845d1bf79190f42cdbba",
          "url": "https://github.com/endavis/infrafoundry/commit/1c5647e9425785d40bfbb89cdfc8e84bf4aeb0f1"
        },
        "date": 1796930859327,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 65.71546203226623,
            "unit": "iter/sec",
            "range": "stddev: 0.00024240764828253338",
            "extra": "mean: 15.217118910447605 msec\nrounds: 67"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9969.161416846482,
            "unit": "iter/sec",
            "range": "stddev: 0.000008040839066224134",
            "extra": "mean: 100.30933979162386 usec\nrounds: 11613"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "46b34485c3cb04db0e3cc3d9d6d408cd5933acb1",
          "message": "feat: schedule health checks and notify on status changes (merges PR #1894, addresses #1756)\n\nhealth check gains --due-only, which runs only the checks whose\nhealth.checks.<name>.interval has elapsed, and --unattended, which fails\nfast with a clear message before anything decrypts SOPS when the age key\nis missing or passphrase-protected or the bitwarden backend cannot unlock\nunattended. Notifications (generic webhook and ntfy, configured under\nhealth.notify with secret:// URL, token and header values) fire only on\nstatus transitions, derived from the recorded results with no new table.\nhealth.mute silences matching transitions until a time or in a daily\nwindow. The health checks docs gain scheduling (systemd user timer),\ncadence, notification, muting and unattended sections, and ADR-0054\nrecords the design.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-10T20:57:37Z",
          "tree_id": "a25dbfeba90513b2202f767928236a20509a6f00",
          "url": "https://github.com/endavis/infrafoundry/commit/46b34485c3cb04db0e3cc3d9d6d408cd5933acb1"
        },
        "date": 1796936303718,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 83.75318881936374,
            "unit": "iter/sec",
            "range": "stddev: 0.0008162946679330648",
            "extra": "mean: 11.939843892472783 msec\nrounds: 93"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12375.151073386038,
            "unit": "iter/sec",
            "range": "stddev: 0.000017398679521198518",
            "extra": "mean: 80.80709431908245 usec\nrounds: 13836"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "a307073f6e62739dd30d5745f4fcbdb11969fc70",
          "message": "fix: deliver orchestration events through the health.notify notifiers (merges PR #1896, addresses #1895)\n\nThe environment notifications block was parsed but never reached the\nnotification manager, so configured channels received nothing and nothing\nwarned. Orchestration events (drift, policy, plan/apply/destroy failures\nand completions) now go to the health.notify notifiers that opt in with an\nevents: list, reusing their secret:// resolution and delivery. Payloads\ncarry whitelisted, scrubbed fields only; remediator re-emits are skipped;\na setup or delivery failure warns and never changes a run's result. The\nnotifications block is deprecated and ignored, with a warning on load and\nin config doctor. The unused NotificationManager and its notifiers are\nremoved. ADR-0055 records the decision; the notifications, drift and health\ndocs describe the new path and the migration.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-10T22:44:14Z",
          "tree_id": "df1573a45ef44da687a198111eca11a766c32ffb",
          "url": "https://github.com/endavis/infrafoundry/commit/a307073f6e62739dd30d5745f4fcbdb11969fc70"
        },
        "date": 1796942702325,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 64.82704594493622,
            "unit": "iter/sec",
            "range": "stddev: 0.0003081347664711884",
            "extra": "mean: 15.425660469696478 msec\nrounds: 66"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10324.718528703032,
            "unit": "iter/sec",
            "range": "stddev: 0.000007041986404206057",
            "extra": "mean: 96.85494061847493 usec\nrounds: 10963"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "469d7a5025ca67da2c0133781405a82e087fbea6",
          "message": "fix: move kea reservations with a subnet whose cidr changes (merges PR #1901, addresses #1899)\n\nA managed reservation row resolved its subnet_ref only through the\nYAML-first name map, so after a renumber it pointed at the new CIDR,\nwhich is not live yet. The live reservation on the old subnet then\ncounted as unmanaged, was planned again as an add, and blocked the old\nsubnet's delete.\n\nManaged rows now also resolve through the managed subnet rows (the CIDR\nthey were last applied against). The old managed reservations are\ndeleted, the old subnet is deleted unless unmanaged reservations still\nuse it, and both are added under the new CIDR. Covers DHCPv4 and\nDHCPv6; the DHCPv6 reservation plan also gains the pending-subnet\nhandling DHCPv4 already had. ADR-0018 amended.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-11T15:20:40Z",
          "tree_id": "051c4faeff4e70e2ec151bb700633b1a6d1771aa",
          "url": "https://github.com/endavis/infrafoundry/commit/469d7a5025ca67da2c0133781405a82e087fbea6"
        },
        "date": 1797002484171,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 63.414960356083185,
            "unit": "iter/sec",
            "range": "stddev: 0.0007363616023452849",
            "extra": "mean: 15.769149651515525 msec\nrounds: 66"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10206.532550555106,
            "unit": "iter/sec",
            "range": "stddev: 0.000016562103756040308",
            "extra": "mean: 97.97646703685011 usec\nrounds: 11346"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "70bc69db01f6e369816571884fc27f4d6996958e",
          "message": "feat: add --connect-address and report changed guest addresses (merges PR #1905, addresses #1900)\n\nPart A of #1900, the in-place re-addressing design (ADR-0056):\n\n- `infra plan` and `infra apply` take a repeatable\n  `--connect-address <provider-id>=<ip>`, so a device being renumbered is\n  reached at its current address while config already holds the new one.\n  Supported for OPNsense (API and SSH install target); other bases are\n  rejected with a pointer to the follow-up.\n- The Terraform runner warns when a Proxmox VM's configured static guest\n  address differs from the deployed one, instead of showing only a tag\n  change.\n- ADR-0056 covers the whole design, including the OPNsense cutover, the\n  interface ipv4 handling fix and the other providers, which follow in\n  separate issues. New renumbering guide.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-11T16:07:50Z",
          "tree_id": "435c32374e41eb8eb501bbbe8ebb05d8b72a8a66",
          "url": "https://github.com/endavis/infrafoundry/commit/70bc69db01f6e369816571884fc27f4d6996958e"
        },
        "date": 1797005314460,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 66.45814095778444,
            "unit": "iter/sec",
            "range": "stddev: 0.0001838163684077822",
            "extra": "mean: 15.047065499999773 msec\nrounds: 66"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10728.374335319591,
            "unit": "iter/sec",
            "range": "stddev: 0.00000625174149619322",
            "extra": "mean: 93.21076695728577 usec\nrounds: 11470"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "2266e8d04b9e2c8fb988535e95d5de6fce1af6d2",
          "message": "fix: keep interface addresses and settings on opnsense assignment updates (merges PR #1906, addresses #1902)\n\nAn interfaces.assignments entry with ipv4: {} (or ipv6: {}, or no block)\nparsed as type \"none\", so any update of that optN interface sent\nipv4Type none, and the controller's setItem rebuilt the node from the\npayload: the address was lost, along with every field InfraFoundry does\nnot model (gateway, MTU, MSS, DHCP client options, track6 prefix id).\nPlans never showed it because the live address was read from a list\nthe parser dropped.\n\n- Live ipv4/ipv6 are read from the interfacesInfo row's config node.\n- An absent or empty ipv4/ipv6 block is unmanaged: not compared, never\n  projected (an unsupported live mode no longer matters), and sent as\n  \"keep\" on update; type: none still clears. An unset spoof_mac keeps\n  the live one.\n- setItem updates the node in place, so unmodelled children survive;\n  addItem rejects \"keep\".\n- export_to_yaml emits typed blocks.\n\nAddresses #1902.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-11T16:35:38Z",
          "tree_id": "45ca9e4fcc6e6fd759cf924a8aa90a898b74e1c9",
          "url": "https://github.com/endavis/infrafoundry/commit/2266e8d04b9e2c8fb988535e95d5de6fce1af6d2"
        },
        "date": 1797006985717,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 46.02899720957456,
            "unit": "iter/sec",
            "range": "stddev: 0.0001798715267301794",
            "extra": "mean: 21.72543528260895 msec\nrounds: 46"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6244.91111626922,
            "unit": "iter/sec",
            "range": "stddev: 0.000010911003354764586",
            "extra": "mean: 160.1303815829826 usec\nrounds: 6646"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "9e10bfe792b9a7adbf9a668416863e98bbf9e91e",
          "message": "feat: change an opnsense interface address in place with a cutover (merges PR #1909, addresses #1903)\n\n* feat: change an opnsense interface address in place with a cutover\n\nAddresses #1903 (Part B of the ADR-0056 design).\n\n- Controller: new setAddress action for lan, wan and optN that changes\n  only ipaddr/subnet on a static-IPv4 interface, with an optional\n  detached reconfigure so the reply is sent before the address moves.\n- Address-only updates go through setAddress; other updates keep setItem.\n- Management cutover: when an update changes the address the API connects\n  through, the run needs --connect-address <id>=<current> and an api_url\n  at the new address, or it fails before any write. With them, the runner\n  applies deletes and every other change at the current address, then\n  moves the management address last, releases the override, polls until\n  the firewall answers at the new address, and only then applies virtual\n  IPs, finalization hooks and the post-apply (HA sync) hook. A cutover in\n  a run that also updates firmware is refused.\n- Static IPv4 only; static IPv6 is a follow-up (#1908).\n- Docs: opnsense provider page, renumbering guide, ADR-0014 and ADR-0056.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\n* fix: skip firmware in a cutover run and stop logging the api_url host\n\nPart of #1903.\n\n- system.firmware with update: true is a standing setting, so refusing a\n  cutover in a firmware-update run blocked every cutover on such boxes.\n  The runner now leaves system.firmware out of a run that carries a\n  management address cutover, with a printed note; it runs on the next\n  apply.\n- The api_url hostname lookup no longer logs the host, which comes from\n  the resolved credentials (CodeQL py/clear-text-logging-sensitive-data).\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\n* fix: reconfigure the named interface after an assignment write\n\nPart of #1903.\n\nThe controller ran configd 'interface reconfigure all', but that action\nruns rc.configure_interface with its argument as the interface name, so\n'all' changed nothing. A live cutover saved the new address to\nconfig.xml while the interface kept the old one, and the poll timed out.\naddItem, setItem and setAddress now call\nconfigdpRun('interface reconfigure', [<ifname>]) like the core\nInterfaces OverviewController; setAddress keeps its detach flag.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-11T18:41:26Z",
          "tree_id": "90f62929307c5a5765c61377ede37d5a7f1462ae",
          "url": "https://github.com/endavis/infrafoundry/commit/9e10bfe792b9a7adbf9a668416863e98bbf9e91e"
        },
        "date": 1797014541284,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 81.58626488703281,
            "unit": "iter/sec",
            "range": "stddev: 0.0008276947428770077",
            "extra": "mean: 12.256965083334 msec\nrounds: 84"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12786.85526726781,
            "unit": "iter/sec",
            "range": "stddev: 0.000005078305843295304",
            "extra": "mean: 78.20531155614398 usec\nrounds: 13837"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "f45c9ac73b642686b0fb4818a7c0fa378ce4b6cb",
          "message": "feat: let the bitwarden backend set a login item's uri (merges PR #1911, addresses #1910)\n\nupdate_field now writes uri on an existing login item: it replaces the\nfirst login URI and keeps its match setting, or adds one when the item\nhas none, leaving the other URIs untouched. An item without a login is\nrefused. totp and the SSH key fields stay refused. describe_field\nreports whether the first URI exists so --dry-run is accurate.\n\nThe vault-held api_url of a renumbered device can now be moved with\nsecrets set; the renumbering guide says so.\n\nAddresses #1910\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-11T19:02:38Z",
          "tree_id": "90ede88f82235e24f240e0cc77ae5ccc4c70eef2",
          "url": "https://github.com/endavis/infrafoundry/commit/f45c9ac73b642686b0fb4818a7c0fa378ce4b6cb"
        },
        "date": 1797015801243,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 66.43837534918967,
            "unit": "iter/sec",
            "range": "stddev: 0.00014601875995091595",
            "extra": "mean: 15.051542045454259 msec\nrounds: 66"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10715.149684357248,
            "unit": "iter/sec",
            "range": "stddev: 0.000006166205770957506",
            "extra": "mean: 93.32580780088145 usec\nrounds: 11332"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "cf0fd1c164c10ec997cc7a831ad26be3cee9d3b1",
          "message": "fix: decode live authorizedkeys before comparing opnsense system users (merges PR #1912, addresses #1907)\n\nThe auth/user search rows return authorizedkeys base64-encoded, so the\ncomparison against the plaintext desired value never matched and every\nplan reported an update. Decode the live value (falling back to the raw\nvalue when it is not valid base64/UTF-8) and normalise trailing\nwhitespace on both sides.\n\nAddresses #1907\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-11T19:23:11Z",
          "tree_id": "3333d3c08a12c941b8cebe3fe4598e3b624357c0",
          "url": "https://github.com/endavis/infrafoundry/commit/cf0fd1c164c10ec997cc7a831ad26be3cee9d3b1"
        },
        "date": 1797017030725,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 46.552724449416516,
            "unit": "iter/sec",
            "range": "stddev: 0.0003430072356665099",
            "extra": "mean: 21.481019893617283 msec\nrounds: 47"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6252.8131616843175,
            "unit": "iter/sec",
            "range": "stddev: 0.000009443209590160774",
            "extra": "mean: 159.92801546154473 usec\nrounds: 6597"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "920f5fb77a4e477fb8d58cefea3b59bb5a1ffe49",
          "message": "feat: support the connect-address cutover for mikrotik (merges PR #1917, addresses #1913)\n\nExtend --connect-address to MikroTik REST. Steps before the first one that\ntouches the management path run at the old address; the override is then\nreleased, the device is polled at the configured api_url, and the rest run\nthere. Without the option, a plan that removes the live management address\nis refused before any write. The OPNsense poll loop moves to a shared\npoll_until helper in core/connect_address.py.\n\nAddresses #1913\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-11T19:33:03Z",
          "tree_id": "21212d5353eab839bb8c4b2614ea2396fdf65164",
          "url": "https://github.com/endavis/infrafoundry/commit/920f5fb77a4e477fb8d58cefea3b59bb5a1ffe49"
        },
        "date": 1797017625344,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 45.923098363275976,
            "unit": "iter/sec",
            "range": "stddev: 0.00021751423741107466",
            "extra": "mean: 21.77553422222237 msec\nrounds: 45"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6315.208177636518,
            "unit": "iter/sec",
            "range": "stddev: 0.000008390134972432307",
            "extra": "mean: 158.3479074436866 usec\nrounds: 6623"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "983fd27016f337185e5a0123b5a74b058898c685",
          "message": "feat: connect to aiqum at its current address and document re-addressing as a redeploy (merges PR #1918, addresses #1914)\n\n--connect-address now accepts aiqum: load_settings takes the host from\nthe override for every call of the run. AIQUM's REST API cannot change\nthe appliance's own network settings, so there is no cutover; while the\noverride is set the plan (and the apply result) carries a note that\nre-addressing AIQUM is a redeploy. The renumbering guide, the AIQUM\nprovider page, the CLI reference and ADR-0056 say so, including the TLS\ncaveat for an IP connection with host-name verification.\n\nAddresses #1914\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-11T19:46:25Z",
          "tree_id": "39100d13c5b98e289272444536402866c875a878",
          "url": "https://github.com/endavis/infrafoundry/commit/983fd27016f337185e5a0123b5a74b058898c685"
        },
        "date": 1797018440226,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 76.21394137426252,
            "unit": "iter/sec",
            "range": "stddev: 0.0014303466337777769",
            "extra": "mean: 13.12095899999866 msec\nrounds: 84"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13020.362841195829,
            "unit": "iter/sec",
            "range": "stddev: 0.000005384431569990499",
            "extra": "mean: 76.80277517582276 usec\nrounds: 13922"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "a982c6b0b3553854c34864e04c46de4b28631ba6",
          "message": "feat: manage ontap cluster and node management lifs with a connect-address cutover (merges PR #1919, addresses #1915)\n\nAdd network.ip.management_interface, an update-only resource type for\nthe cluster and node management LIFs (identity: name; role: cluster or\nnode). InfraFoundry changes their address and netmask but never creates\nor deletes them. Live rows come from a cluster-scope listing in the\nshared service layer.\n\nSteps run data LIFs first, then node management LIFs, then the cluster\nmanagement LIF last. With --connect-address ontap=<old>, the run\nconnects at the old address, sends the cluster LIF update last\n(tolerating a lost response), releases the override and polls the\ncluster-scope listing at the configured host. Without the option, an\nupdate of the LIF carrying the connection is refused. When the run\nconnects by IP, the certificate is still checked against the configured\nhost name (ConnectionParams.check_host_name). A new address outside the\nlive subnet warns that routes stay unmanaged.\n\nADR-0042, ADR-0056, the ONTAP provider page, the renumbering guide and\nthe CLI reference are updated.\n\nAddresses #1915\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-11T20:19:48Z",
          "tree_id": "cc962b57ee3219be7f5f631e1c2c77552fd1f7e5",
          "url": "https://github.com/endavis/infrafoundry/commit/a982c6b0b3553854c34864e04c46de4b28631ba6"
        },
        "date": 1797020433345,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 47.06524542015831,
            "unit": "iter/sec",
            "range": "stddev: 0.0004394884085739954",
            "extra": "mean: 21.247100510639093 msec\nrounds: 47"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 5711.335145229437,
            "unit": "iter/sec",
            "range": "stddev: 0.00003736815156249578",
            "extra": "mean: 175.09040785940917 usec\nrounds: 6718"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "220a0c46a7c627e741cbeceff880c43e97967dff",
          "message": "feat: check the aiqum certificate against the configured host name when connecting by ip (merges PR #1921, addresses #1920)\n\nWith --connect-address aiqum=<ip>, AiqumSettings keeps the configured\nhost as configured_host. connection_params() passes check_host_name when\nthat host is a DNS name and no tls_fingerprint is pinned, and\nconnect_aiqum mounts ServerNameAdapter on the client's base URL, keeping\nverify and ca_bundle as configured. This mirrors the ONTAP change in\n#1915. The TLS caveat is dropped from the AIQUM provider page and the\nrenumbering guide.\n\nAddresses #1920\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-11T21:38:03Z",
          "tree_id": "3ef9c15cdb42e7df41c2696df2503affee958fcd",
          "url": "https://github.com/endavis/infrafoundry/commit/220a0c46a7c627e741cbeceff880c43e97967dff"
        },
        "date": 1797025124825,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 45.55879110643526,
            "unit": "iter/sec",
            "range": "stddev: 0.0016758040012323297",
            "extra": "mean: 21.9496605531912 msec\nrounds: 47"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6132.72435568828,
            "unit": "iter/sec",
            "range": "stddev: 0.000024366638669698074",
            "extra": "mean: 163.05966842818736 usec\nrounds: 6623"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "d330feaa7747048d0e5327aee6205fd73b1964f5",
          "message": "docs: document static-address cloud-init vms as a redeploy when renumbering (merges PR #1922, addresses #1916)\n\nA changed network-data file never reaches an existing cloud-init VM\n(lifecycle.ignore_changes on network_data_file_id, #1876), so a VM with\na static guest address is redeployed to take a new one. The plan's guest\naddress warning now says so, and the renumbering guide and ADR-0056\nrecord the decision, including why a Proxmox-API reboot was not chosen.\n\nAddresses #1916\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-11T22:02:56Z",
          "tree_id": "1af4d501f524378f7abc9944ce7c3249bdd8bee0",
          "url": "https://github.com/endavis/infrafoundry/commit/d330feaa7747048d0e5327aee6205fd73b1964f5"
        },
        "date": 1797026623606,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 46.74253147931558,
            "unit": "iter/sec",
            "range": "stddev: 0.0002277560360900404",
            "extra": "mean: 21.393792085106007 msec\nrounds: 47"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6326.010891381079,
            "unit": "iter/sec",
            "range": "stddev: 0.00001054975272294121",
            "extra": "mean: 158.07750210522994 usec\nrounds: 6650"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "57de6f9d311a5bca72218a2a009b5aafaa6ad89d",
          "message": "feat: manage ontap network routes and move them with a management cutover (merges PR #1925, addresses #1923)\n\nAdd network.ip.route to the ONTAP provider: routes are matched by scope\n(cluster or SVM), destination and gateway, and are created or deleted,\nnever updated, so a gateway change is a create plus a delete. Deletes\nfollow the managed-set rules (ADR-0018); deleting the only cluster-scope\nroute to a destination is refused unless the plan creates a replacement.\n\nStep order: data LIFs, node management LIFs, route creates, the cluster\nmanagement LIF, then route deletes. In a --connect-address cutover the\nroute deletes run after the poll, at the new address. The management\nLIF \"outside its current subnet\" warning now fires only when no declared\ncluster-scope route has a gateway in the new subnet.\n\nThe pynetappfoundry service layer gains list_routes, create_route and\ndelete_route. The ONTAP provider page, the renumbering guide, ADR-0042\nand ADR-0056 are updated.\n\nAddresses #1923\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-12T13:08:25Z",
          "tree_id": "16be4b100ac5aa4a50a1a2dd3dbdef2897e9a241",
          "url": "https://github.com/endavis/infrafoundry/commit/57de6f9d311a5bca72218a2a009b5aafaa6ad89d"
        },
        "date": 1797080957125,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 64.31711377536364,
            "unit": "iter/sec",
            "range": "stddev: 0.0008367171530769597",
            "extra": "mean: 15.547961363637018 msec\nrounds: 66"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10570.155418865328,
            "unit": "iter/sec",
            "range": "stddev: 0.000007049809618113624",
            "extra": "mean: 94.60598831075151 usec\nrounds: 11378"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "e9518b1998ac418b1bf71e1b98ea2ef469abd3f4",
          "message": "feat: manage mikrotik ip routes and move them with a management cutover (merges PR #1929, addresses #1926)\n\nAdd an ip.route resource type keyed on dst-address, gateway and\nrouting-table. Routes are created after the address and deleted before\nit, so a connect-address cutover creates the new route before the poll\nand removes the old one afterwards. Refuse deleting or disabling the\nlast default route in a table, and warn when a cutover leaves no\ndefault route through the new management subnet.\n\nAddresses #1926\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-12T17:15:36Z",
          "tree_id": "1dca6aa927a81a7fd57d664ba8458b35754cc51c",
          "url": "https://github.com/endavis/infrafoundry/commit/e9518b1998ac418b1bf71e1b98ea2ef469abd3f4"
        },
        "date": 1797095782457,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 83.41657554506683,
            "unit": "iter/sec",
            "range": "stddev: 0.00009648564654307983",
            "extra": "mean: 11.98802508333296 msec\nrounds: 84"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12910.323541445003,
            "unit": "iter/sec",
            "range": "stddev: 0.000005093356421172184",
            "extra": "mean: 77.45739266640206 usec\nrounds: 13854"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "291c221e5b743066bfad6121ee050eb20134fd12",
          "message": "fix: report blueprint guest addresses that only live in first-boot variables (merges PR #1930, addresses #1928)\n\nBlueprint inputs can be marked guest_address (true, or the provider that\nchanges the address in place). The configured values are recorded in the\nresource extra_data on each apply and compared on plan and apply, so a\nchanged first-boot address is reported with the right action (redeploy or\n--connect-address) instead of being silently ignored. Marks the routeros-chr,\nopenwrt-vm, opnsense-vm and ontap-cluster address inputs.\n\nAddresses #1928\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-12T17:40:47Z",
          "tree_id": "a55f94ee4444c0ac6e64fb0e270beebc9edc8ff4",
          "url": "https://github.com/endavis/infrafoundry/commit/291c221e5b743066bfad6121ee050eb20134fd12"
        },
        "date": 1797097296736,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 63.126546135563075,
            "unit": "iter/sec",
            "range": "stddev: 0.00027141019421221026",
            "extra": "mean: 15.841196156249682 msec\nrounds: 64"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10708.362405608274,
            "unit": "iter/sec",
            "range": "stddev: 0.000006653658947186096",
            "extra": "mean: 93.3849604750276 usec\nrounds: 11284"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "d9c32e7fb1bf3e0ca16a7183d6db4980209af097",
          "message": "feat: manage ontap ntp servers (merges PR #1932, addresses #1927)\n\nAdd cluster.ntp.server to the ONTAP provider: the normalized server\n(IP or host name) is the identity, and servers are created or deleted,\nnever updated, so changing a server is a create plus a delete. Deletes\nfollow the managed-set rules (ADR-0018). NTP steps run after every LIF\nand route step (creates before deletes), so in a renumber the cluster\nis already on its new subnet when ONTAP validates the new server, and\nin a cutover they run at the new address.\n\nThe generic _released_of replaces _released_routes for routes and NTP.\nThe pynetappfoundry service layer gains list_ntp_servers,\ncreate_ntp_server and delete_ntp_server. Export-policy rules, the other\nhalf of the issue, move to #1931.\n\nAddresses #1927\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-12T18:44:47Z",
          "tree_id": "bdb822da3a83f37b24e4529a83e9f93f9be8d572",
          "url": "https://github.com/endavis/infrafoundry/commit/d9c32e7fb1bf3e0ca16a7183d6db4980209af097"
        },
        "date": 1797101137494,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 62.587497730513675,
            "unit": "iter/sec",
            "range": "stddev: 0.0011845393895427742",
            "extra": "mean: 15.97763189552254 msec\nrounds: 67"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10493.687935780748,
            "unit": "iter/sec",
            "range": "stddev: 0.00001042792122045149",
            "extra": "mean: 95.29538195911657 usec\nrounds: 11352"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "fd49e6ac3ca03ce97bdba05f572d334a6ae31a9e",
          "message": "feat: manage ontap nfs export policy rules (merges PR #1933, addresses #1931)\n\nAdd protocols.nfs.export_policy.rule to the ontap provider. A rule is\nidentified by svm, policy and its sorted client matches. A change to\nro_rule, rw_rule, superuser or protocols updates the rule in place\n(other rule fields are not managed); a change of clients is a create plus a delete. Deletes\nrun highest index first within a policy, after NTP. A rule naming an\nexport policy that does not exist is refused at plan and validate.\n\nDocuments the type in the ontap provider page and the renumbering\nguide, and adds it to ADR-0042.\n\nAddresses #1931\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-12T19:45:58Z",
          "tree_id": "12d78d4790cd06ba64b1be80870f3576a05d6c30",
          "url": "https://github.com/endavis/infrafoundry/commit/fd49e6ac3ca03ce97bdba05f572d334a6ae31a9e"
        },
        "date": 1797104807513,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 62.82856834141054,
            "unit": "iter/sec",
            "range": "stddev: 0.0006912318023876384",
            "extra": "mean: 15.916326384615331 msec\nrounds: 65"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10492.756915239463,
            "unit": "iter/sec",
            "range": "stddev: 0.0000066302908553457515",
            "extra": "mean: 95.3038375021936 usec\nrounds: 11194"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "dd64ac058ec7669f48f9bb7f7286aad88501a232",
          "message": "feat: declare static routes on hosts (merges PR #1941, addresses #1924)\n\nAdd an optional routes list to the host resource: destination, gateway\nand an optional interface. When a host declares routes, the provider\nwrites a built-in routes.yml playbook that runs first for that host. It\nwrites one systemd-networkd drop-in per network file\n(90-infrafoundry-routes.conf, marked as managed), reloads networkd only\nwhen a drop-in changed or was removed, deletes routes it wrote earlier\nthat are no longer declared, and checks every declared route is\ninstalled. Hand-written drop-ins and routes are never touched.\nroutes: [] removes every managed drop-in on the host.\n\nNetplan hosts on the networkd renderer are covered by the same\ndrop-ins; a link not managed by networkd fails with a clear message.\nThe host's ansible.vars file is not passed to the built-in playbook.\n\nAddresses #1924\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-14T12:23:27Z",
          "tree_id": "0c959c3b3cd0279c9aa92705602fb3311a8f6588",
          "url": "https://github.com/endavis/infrafoundry/commit/dd64ac058ec7669f48f9bb7f7286aad88501a232"
        },
        "date": 1797251070782,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 62.42045305159906,
            "unit": "iter/sec",
            "range": "stddev: 0.0010120783097578897",
            "extra": "mean: 16.020389970149097 msec\nrounds: 67"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10495.793696694223,
            "unit": "iter/sec",
            "range": "stddev: 0.000009204104451729696",
            "extra": "mean: 95.27626293902499 usec\nrounds: 11303"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "666fd9e2a48df169d4c8827021acdca756f9e156",
          "message": "feat: cut over a static ipv6 opnsense management address (merges PR #1942, addresses #1908)\n\nExtend the OPNsense management-address cutover from static IPv4 to\nstatic IPv6. The setAddress controller action takes exactly one family\nand, for IPv6, writes only ipaddrv6/subnetv6 of a node that already has\na static IPv6 address. The service picks the family from the address,\ncompares IPv6 addresses in compressed form, and routes IPv6-only\naddress changes on any interface through setAddress. The manager finds\nwhich stack carries the connect address, holds that address back in the\nforward pass (ipv6: keep), sets it last and polls for it at the new\naddress. Static-to-non-static changes stay refused, and changing both\nmanagement addresses of one interface in one run fails. scp now\nbrackets an IPv6 host when installing the controller.\n\nAddresses #1908\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-14T13:04:22Z",
          "tree_id": "48f97cff2ead4ddb8d80e81bde01070be19724c3",
          "url": "https://github.com/endavis/infrafoundry/commit/666fd9e2a48df169d4c8827021acdca756f9e156"
        },
        "date": 1797253506540,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 46.480069021043775,
            "unit": "iter/sec",
            "range": "stddev: 0.0002023137769879141",
            "extra": "mean: 21.514597999999776 msec\nrounds: 47"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6205.509821299196,
            "unit": "iter/sec",
            "range": "stddev: 0.000018107479182040423",
            "extra": "mean: 161.1471142254414 usec\nrounds: 6636"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "00678641154acae48c2be101ab451526f6111d29",
          "message": "feat: let the host provider run on the controller without ssh (merges PR #1943, addresses #1940)\n\nAdd an optional connection field to the host resource: ssh (default)\nor local. A local host is rendered into the inventory as\nansible_connection: local only, so the built-in and user playbooks run\non the controller without SSH. A local host takes no address and no\nSSH-only field (ssh_user, ssh_port, ssh_private_key_file); doctor skips\nits SSH probe, and it cannot be a certificate install target.\nbecome in the built-in playbooks needs passwordless sudo on the\ncontroller.\n\nAddresses #1940\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-14T13:37:35Z",
          "tree_id": "35804021189b30ab797638289e9732e9116d17b7",
          "url": "https://github.com/endavis/infrafoundry/commit/00678641154acae48c2be101ab451526f6111d29"
        },
        "date": 1797255508614,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 82.90856503523285,
            "unit": "iter/sec",
            "range": "stddev: 0.00013556406637115843",
            "extra": "mean: 12.061480012047484 msec\nrounds: 83"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12056.963953617631,
            "unit": "iter/sec",
            "range": "stddev: 0.000012389192314075129",
            "extra": "mean: 82.93961928118355 usec\nrounds: 13661"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "ca4f1b801629a8f407e91e807fde70f33a9d1be2",
          "message": "feat: bind opnsense ip alias virtual ips to a carp vhid (merges PR #1945, addresses #1944)\n\nAn ipalias virtual IP now accepts an optional vhid, so on an HA pair the\nalias is active only on the CARP master for that VHID instead of being\nsynced onto both nodes. The payload always carries vhid for an ipalias\n(\"\" when unset) so removing it from config clears it on the box. The\nvhid is part of the identity for CARP only, so changing an alias's vhid\nis an in-place update and existing aliases keep their identity. Plan\nrefuses an ipalias vhid that names no CARP virtual IP on the same\ninterface in config; vhid on proxyarp warns.\n\nAddresses #1944\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-14T15:55:52Z",
          "tree_id": "471fb897b8dd0a46939cefb59621bf8db9dc4c38",
          "url": "https://github.com/endavis/infrafoundry/commit/ca4f1b801629a8f407e91e807fde70f33a9d1be2"
        },
        "date": 1797263813315,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 83.94413020942346,
            "unit": "iter/sec",
            "range": "stddev: 0.00011694488706975634",
            "extra": "mean: 11.912685228915997 msec\nrounds: 83"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13011.572067622898,
            "unit": "iter/sec",
            "range": "stddev: 0.000004728232905716308",
            "extra": "mean: 76.85466404849967 usec\nrounds: 13877"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "49699333+dependabot[bot]@users.noreply.github.com",
            "name": "dependabot[bot]",
            "username": "dependabot[bot]"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "2030112b73faf8ce263ba346a6312d013e634cc7",
          "message": "chore(deps): Bump pip-licenses from 5.5.5 to 6.0.1 (merges PR #1938)\n\nBumps [pip-licenses](https://github.com/raimon49/pip-licenses) from 5.5.5 to 6.0.1.\n- [Release notes](https://github.com/raimon49/pip-licenses/releases)\n- [Changelog](https://github.com/poetry-in-the-code/pip-licenses/blob/master/CHANGELOG.md)\n- [Commits](https://github.com/raimon49/pip-licenses/compare/v-5.5.5...v-6.0.1)\n\n---\nupdated-dependencies:\n- dependency-name: pip-licenses\n  dependency-version: 6.0.1\n  dependency-type: direct:production\n  update-type: version-update:semver-major\n...\n\nSigned-off-by: dependabot[bot] <support@github.com>\nCo-authored-by: dependabot[bot] <49699333+dependabot[bot]@users.noreply.github.com>",
          "timestamp": "2026-12-15T09:24:07Z",
          "tree_id": "76b8e7107d81af6b734edf1d8576c439a074ebd0",
          "url": "https://github.com/endavis/infrafoundry/commit/2030112b73faf8ce263ba346a6312d013e634cc7"
        },
        "date": 1797326690181,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 61.40657126007963,
            "unit": "iter/sec",
            "range": "stddev: 0.0003576098149473555",
            "extra": "mean: 16.28490207936588 msec\nrounds: 63"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9434.485570446248,
            "unit": "iter/sec",
            "range": "stddev: 0.000010956612215909698",
            "extra": "mean: 105.99412045660696 usec\nrounds: 10510"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "49699333+dependabot[bot]@users.noreply.github.com",
            "name": "dependabot[bot]",
            "username": "dependabot[bot]"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "9e262af59c4ae9343e1bdf56a1372fdd8629060f",
          "message": "chore(deps): Bump cryptography from 50.0.2 to 51.0.1 (merges PR #1939)\n\nBumps [cryptography](https://github.com/pyca/cryptography) from 50.0.2 to 51.0.1.\n- [Changelog](https://github.com/pyca/cryptography/blob/main/CHANGELOG.rst)\n- [Commits](https://github.com/pyca/cryptography/compare/50.0.2...51.0.1)\n\n---\nupdated-dependencies:\n- dependency-name: cryptography\n  dependency-version: 51.0.1\n  dependency-type: direct:production\n  update-type: version-update:semver-major\n...\n\nSigned-off-by: dependabot[bot] <support@github.com>\nCo-authored-by: dependabot[bot] <49699333+dependabot[bot]@users.noreply.github.com>",
          "timestamp": "2026-12-15T09:31:38Z",
          "tree_id": "2a5aeb3d28d7783a4caa2d632e7afa59c1ba1478",
          "url": "https://github.com/endavis/infrafoundry/commit/9e262af59c4ae9343e1bdf56a1372fdd8629060f"
        },
        "date": 1797327143326,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 65.64039683152487,
            "unit": "iter/sec",
            "range": "stddev: 0.00039598184485824364",
            "extra": "mean: 15.234520939394043 msec\nrounds: 66"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10519.168516518366,
            "unit": "iter/sec",
            "range": "stddev: 0.0000067471287620862696",
            "extra": "mean: 95.06454796590519 usec\nrounds: 11258"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "436ef9bc80bc88b00f5dc088645d66d0c7a7e93c",
          "message": "fix: resolve secret:// values behind package. references (merges PR #1950, addresses #1949)\n\nresolve_package_secret() returned the raw package secrets value, so a\nsecret:// URI reached its callers unresolved (the aiqum manager sent it\nas the ONTAP password). It now resolves URI values through the\nenvironment's SecretRefLookup and names only the reference on failure.\nThe kubernetes validator skips the offline base64 check for URI values,\nand plan-time validation checks the URI's backend offline.\n\nAddresses #1949\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Sonnet 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-15T11:26:06Z",
          "tree_id": "053c796bcb13a9ff3b85c2453a4ddd90e80e87c9",
          "url": "https://github.com/endavis/infrafoundry/commit/436ef9bc80bc88b00f5dc088645d66d0c7a7e93c"
        },
        "date": 1797334013674,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 64.93510886285992,
            "unit": "iter/sec",
            "range": "stddev: 0.0008303972044658499",
            "extra": "mean: 15.399989582091191 msec\nrounds: 67"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9866.415860131474,
            "unit": "iter/sec",
            "range": "stddev: 0.00001962560723501905",
            "extra": "mean: 101.35392772575416 usec\nrounds: 11401"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "ec4737f5292a5bc55b5aeb2a53fffe7581d5bfca",
          "message": "feat: install the current console agent and document stale installers (merges PR #1951, addresses #1948)\n\n* feat: install the current console agent and document stale installers\n\nFetch the latest NetApp Console agent installer with the service-account\ntoken when no mirror is configured: list active releases, request a signed\nURL, download the bundle, check the sha256 and verify the signature with\nopenssl against a pinned signing certificate (subject and issuer, plus an\noptional key fingerprint). The mirror inputs stay as a fallback and win when\nall three are set. Document that a stale installer fails agent registration\nwith a 401, and how to verify the bundle by hand.\n\nAddresses #1948\n\nCo-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\n* feat: pin NetApp's installer signing key by default for the console agent\n\nDefault console_agent_signing_key_sha256 to the SHA-256 of NetApp's current\ninstaller-signing public key, keeping the subject and issuer check. A key\nrotation fails closed with a message that names the input and says the key\nmay have been rotated. The README explains how to re-pin, and names the\nservice-manager log path for the stale-installer 401.\n\nAddresses #1948\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\n---------\n\nCo-authored-by: Claude Sonnet 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-15T12:02:15Z",
          "tree_id": "440454bad8eded0825e5a8f0ee4524da27cd1ecd",
          "url": "https://github.com/endavis/infrafoundry/commit/ec4737f5292a5bc55b5aeb2a53fffe7581d5bfca"
        },
        "date": 1797336176120,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 65.17547514186138,
            "unit": "iter/sec",
            "range": "stddev: 0.0004299694744199925",
            "extra": "mean: 15.34319462686529 msec\nrounds: 67"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10671.165824526084,
            "unit": "iter/sec",
            "range": "stddev: 0.00000639352305283872",
            "extra": "mean: 93.71047329258525 usec\nrounds: 11289"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "1fdc2ee8efb1906b670a01d93d85d062bb8e992f",
          "message": "fix: let certs issue reinstall on a rebuilt target (merges PR #1953, addresses #1952)\n\nAfter a device was destroyed and redeployed at the same address, the\nrecorded install of its previous Let's Encrypt certificate kept every\nswitching client (ONTAP, GL.iNet, MikroTik, OMV) on CA and host-name\nvalidation, so neither plan nor the certificate installer could reach the\nnew device's self-signed certificate, and a correct tls_fingerprint pin\nwas ignored.\n\n`certs issue --target-rebuilt NAME...` clears the install record of the\nnamed certificates and stores that before installing, so the install\nconnects with the configured trust (tls_fingerprint, ca_bundle or\nverify_ssl). Once installed, the client switches back to CA validation.\nThe flag requires names and never trusts less than the configuration.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-15T13:57:07Z",
          "tree_id": "cce84d637596924b7c22c4acbd3aff854306b368",
          "url": "https://github.com/endavis/infrafoundry/commit/1fdc2ee8efb1906b670a01d93d85d062bb8e992f"
        },
        "date": 1797343074639,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 50.696540798178034,
            "unit": "iter/sec",
            "range": "stddev: 0.00031413416339760446",
            "extra": "mean: 19.72521170588307 msec\nrounds: 51"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 8148.812346293414,
            "unit": "iter/sec",
            "range": "stddev: 0.000008535654428236691",
            "extra": "mean: 122.71726940121061 usec\nrounds: 8801"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "48c30666eda02f1d2bf78811e5498b842ec8a1cf",
          "message": "feat: start stopped ova vms on apply (merges PR #1955, addresses #1946)\n\nOVA and disk-image VMs are terraform_data resources running qm scripts, so\nnothing tracked their power state: a stopped one showed no change in the\nplan and stayed stopped after apply.\n\nA new direct runner, proxmox_ova_power (priority -10, before Terraform),\nreads each node's VM list through the Proxmox API once and reconciles the\ndeclared power state:\n- declared running (started, else oncreate, else running) and stopped: plan\n  shows \"1 to start: <vm>\", apply starts it through the API, no rebuild\n- running: no change; oncreate: false alone leaves the VM alone\n- only an explicit started: false shuts a VM down (graceful)\n\nIt runs before Terraform so a VM created or rebuilt in the same apply is\nstill left for its blueprint bootstrap, which boots it itself. The runner is\ndeliberately not DriftDetectable. The validator checks `started`. ADR 0057\nrecords the design.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-15T15:17:20Z",
          "tree_id": "63e70f1e2f9298d7313ba927e44662795ef4130c",
          "url": "https://github.com/endavis/infrafoundry/commit/48c30666eda02f1d2bf78811e5498b842ec8a1cf"
        },
        "date": 1797347889597,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 64.13681305027903,
            "unit": "iter/sec",
            "range": "stddev: 0.001305594469965684",
            "extra": "mean: 15.591669626865711 msec\nrounds: 67"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10499.12084805354,
            "unit": "iter/sec",
            "range": "stddev: 0.000012765308350554897",
            "extra": "mean: 95.24607007313307 usec\nrounds: 11488"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "ed2d79c782f7a912e281f76d1d02fc6b30c54903",
          "message": "fix: remove console registrations on destroy after a device's address changed (merges PR #1956, addresses #1954)\n\nThe console-connector and ontap-cluster destroys looked up Console agents\nonly by the address configured now. After a re-IP they found nothing, the\nconnector destroy reported \"nothing to do\", and the old entries stayed.\n\n- A blueprint input marked `recorded: true` has its configured value stored\n  on the VM's CREATING row (`recorded_inputs`), next to the ADR-0056\n  `guest_addresses`. The destroy workflow passes both to every resource of\n  the package as `package_variables[\"deployed_inputs\"]`.\n- Connector destroy: no agent at the configured address -> delete the agents\n  at the recorded address that are not active; an active agent is never\n  removed by the fallback. When nothing is removed it names every address it\n  searched and writes a warning.\n- ONTAP removal: when the configured agent address has no agent, it uses\n  the recorded one (same one-active-agent rule) and also matches the\n  recorded cluster address. Discovery never falls back.\n- `recorded: true` on the connector's `ip_address` and ontap-cluster's\n  `console_agent_address`; docs and ADR 0056 updated.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-15T16:18:50Z",
          "tree_id": "6f2695d71ff457ce09824652c88a10a4890a3725",
          "url": "https://github.com/endavis/infrafoundry/commit/ed2d79c782f7a912e281f76d1d02fc6b30c54903"
        },
        "date": 1797351575043,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 91.55710158337389,
            "unit": "iter/sec",
            "range": "stddev: 0.0005114019882308676",
            "extra": "mean: 10.922145663265436 msec\nrounds: 98"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13325.743749364909,
            "unit": "iter/sec",
            "range": "stddev: 0.000007262768227832377",
            "extra": "mean: 75.04271572441567 usec\nrounds: 14398"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "cec4496f77fa743fbcf6356c307d9703f7279b89",
          "message": "docs: re-plan the whole environment after every re-ip phase (merges PR #1959, addresses #1958)\n\nAdd a step to the renumbering guide: run a full infra plan without a\nprovider filter after each phase and apply what it shows before the\nnext phase, because an address appears in several providers.\n\nAddresses #1958\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-15T16:33:56Z",
          "tree_id": "9fc70929bf83917cc4f9ba3b36782dc8e6a8f6d7",
          "url": "https://github.com/endavis/infrafoundry/commit/cec4496f77fa743fbcf6356c307d9703f7279b89"
        },
        "date": 1797352483251,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 79.86840750310792,
            "unit": "iter/sec",
            "range": "stddev: 0.00031381667236595465",
            "extra": "mean: 12.520595204819715 msec\nrounds: 83"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 11435.623611785522,
            "unit": "iter/sec",
            "range": "stddev: 0.000007889746461918433",
            "extra": "mean: 87.44604001913832 usec\nrounds: 12544"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "5157e56ee817d5c9e7eb25bbeb243d5722553c53",
          "message": "fix: resolve the aiqum certificate export against the config repo (merges PR #1961, addresses #1957)\n\n* fix: preflight the aiqum certificate export path against the config repo\n\nPhase 0 of the aiqum setup now checks aiqum_cert_export on local runs. A path\noutside the active config repo whose directory does not exist fails before the\nlong install, naming aiqum_cert_export and provider_settings.aiqum.ca_bundle.\nAn outside path whose directory exists produces a warning. Paths under the\nconfig repo and absolute paths in general keep working. The check is skipped\non jumphost runs, which cannot see the operator's config repo.\n\nAddresses #1957\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\n* fix: resolve aiqum cert export against the config repo and refuse paths outside it\n\nHandlers can declare config_repo_paths: package variables that are resolved\non the operator host before the script runs, local or jumphost. A relative\nvalue is taken from the active config repo, and an absolute or ~ value outside\nthe repo fails the setup before anything runs. The resolved absolute path\nreplaces the variable, and relative outputs source and dest of such a handler\nresolve the same way. Handlers without the key behave as before.\n\nThe aiqum blueprint declares aiqum_cert_export, and the config-repo-relative\nform is the documented one. This replaces the script-side check-out preflight.\nFailing on a missing parent directory is tracked in #1960.\n\nAddresses #1957\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-15T18:26:15Z",
          "tree_id": "802e0687c803ae1e8fccab795438cb81cf4bb5d2",
          "url": "https://github.com/endavis/infrafoundry/commit/5157e56ee817d5c9e7eb25bbeb243d5722553c53"
        },
        "date": 1797359222181,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 45.27187872169211,
            "unit": "iter/sec",
            "range": "stddev: 0.0016203657851134585",
            "extra": "mean: 22.088767425524313 msec\nrounds: 47"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6459.460084957132,
            "unit": "iter/sec",
            "range": "stddev: 0.000010258057111124795",
            "extra": "mean: 154.8117004900784 usec\nrounds: 6731"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "063a0eaea02f2cdeaa8aa515e5e295faaa1d547a",
          "message": "feat: let a script output refuse to create missing parent directories (merges PR #1962, addresses #1960)\n\nA script handler's outputs copy-back always created the destination's\nmissing parent directories (ADR 0006). For a destination in a config repo\nthat had since moved, that silently recreated a stale tree (#1957).\n\nAn outputs entry now takes an optional `create_parent` (default true, so\ntoday's `mkdir -p` stays, and k3s-cluster's ~/.kube outputs keep working).\nWith `create_parent: false` the framework never creates directories:\n- the handler checks the parent on the operator host before the script is\n  dispatched (local and jumphost runs) and fails, aborting unless\n  continue_on_error, with a message naming the destination;\n- the copy-back skips the mkdir and fails if the parent is gone;\n- the jumphost preflight in `infra doctor` reports it as FAIL.\n\nThe aiqum certificate export sets it. ADR 0006 gets an update section.\n\nAddresses #1960\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-15T22:30:24Z",
          "tree_id": "d41717adeba8dee2e50738cd35157966e22b1207",
          "url": "https://github.com/endavis/infrafoundry/commit/063a0eaea02f2cdeaa8aa515e5e295faaa1d547a"
        },
        "date": 1797373872557,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 91.44180540917543,
            "unit": "iter/sec",
            "range": "stddev: 0.00037001428104522534",
            "extra": "mean: 10.93591706249993 msec\nrounds: 96"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12780.00904094367,
            "unit": "iter/sec",
            "range": "stddev: 0.00001071472024866975",
            "extra": "mean: 78.24720599150378 usec\nrounds: 14287"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "9a10ae29229acbe3c897e50e1a53426c691d8346",
          "message": "fix: skip the top-level directory of the console agent bundle (merges PR #1964, addresses #1948)\n\nThe live test of the latest-installer download stopped with \"bundle member\nnetapp-console-agent-<version> is not a regular file\". The real NetApp\nbundle wraps its files in a top-level directory named like the installer;\nthat directory entry matched the installer name and was rejected by the\nregular-file check.\n\nextract_bundle() now skips directory members before the candidate checks.\nSymlinks, hardlinks and other non-regular members with a matching name are\nstill rejected, the unsafe-path check still covers every member, and files\nare still extracted flat by name.\n\nAddresses #1948\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-16T10:38:04Z",
          "tree_id": "08b0a9b5513670a65c6de26bfc95d049bf966d2b",
          "url": "https://github.com/endavis/infrafoundry/commit/9a10ae29229acbe3c897e50e1a53426c691d8346"
        },
        "date": 1797417529184,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 40.114684366165356,
            "unit": "iter/sec",
            "range": "stddev: 0.004078286595298267",
            "extra": "mean: 24.9285271914902 msec\nrounds: 47"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6253.705960839147,
            "unit": "iter/sec",
            "range": "stddev: 0.000012293958554903941",
            "extra": "mean: 159.90518362424191 usec\nrounds: 6644"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "52ed27d3f7e3269220dfd33287fa3490e611f3bc",
          "message": "fix: send the tenancy account header when deregistering a console agent (merges PR #1965, addresses #1963)\n\nThe console-connector destroy's agent DELETE carried only the bearer token,\nand the NetApp Console rejected it with HTTP 400 (\"missing required HTTP\nheader 'X-Tenancy-Account-Id'\"). The destroy then aborted after the VM was\ngone and left the agent in the Console.\n\nderegister() now passes the account resolve_account() already returns to\nthe DELETE as X-Tenancy-Account-Id. The test fake Console rejects an agent\nDELETE without that header, so every deregister test checks it.\n\nAddresses #1963\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-16T11:42:48Z",
          "tree_id": "596558948ad7fe6e8e3ba8fa7838125da0bfac88",
          "url": "https://github.com/endavis/infrafoundry/commit/52ed27d3f7e3269220dfd33287fa3490e611f3bc"
        },
        "date": 1797421412567,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 65.65094567629839,
            "unit": "iter/sec",
            "range": "stddev: 0.0006613332937319288",
            "extra": "mean: 15.232073044776028 msec\nrounds: 67"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10307.042834414913,
            "unit": "iter/sec",
            "range": "stddev: 0.000011497469456475901",
            "extra": "mean: 97.02103853309208 usec\nrounds: 11289"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "75427c0b8f118cb6d7dfa8402bfc1c35b3987616",
          "message": "fix: wait for a destroyed connector's console agent to go inactive before deleting it (merges PR #1967, addresses #1966)\n\nThe console-connector destroy deregisters the agent seconds after Terraform\ndestroys its VM. The NetApp Console still lists the agent as active then\nand rejects the DELETE (\"Cannot delete agent in active state\"), and the\nfirst failure stopped the loop, so no agent was removed.\n\nderegister() now:\n- waits, bounded (300 s, re-reading the connector list every 15 s), for an\n  active agent at the configured address to go inactive, then deletes it;\n  an agent that disappears from the list meanwhile counts as removed;\n- tries every agent and raises one error at the end naming each failure\n  (DELETE error or wait timeout) and what was removed.\nThe deployed-address fallback (#1954) is unchanged: it never waits on or\ndeletes an active agent.\n\nAddresses #1966\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-16T12:47:44Z",
          "tree_id": "b08a64526da481904e683447a792ea0c56c2db31",
          "url": "https://github.com/endavis/infrafoundry/commit/75427c0b8f118cb6d7dfa8402bfc1c35b3987616"
        },
        "date": 1797425326295,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 44.67275034807241,
            "unit": "iter/sec",
            "range": "stddev: 0.00024003075895257564",
            "extra": "mean: 22.385010822221496 msec\nrounds: 45"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6208.512362309125,
            "unit": "iter/sec",
            "range": "stddev: 0.00001035182613008144",
            "extra": "mean: 161.06918077039492 usec\nrounds: 6594"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "7eff26cc085963f3b87c070145bf18826ab837e0",
          "message": "fix: give the console agent deregistration room to wait (merges PR #1968, addresses #1966)\n\nPR #1967 made the deregistration wait up to 300 s for a destroyed\nconnector's agent to go inactive, but the blueprint's on_destroy handler\nalso had a 300 s timeout, so the framework killed the script before it\ncould finish or report. Live, the agent stayed active for the whole five\nminutes.\n\nThe wait is now 15 minutes and the handler timeout 20 minutes. A new test\nloads the blueprint and checks the handler timeout outlasts the wait by at\nleast two minutes, so the two cannot drift apart again.\n\nAddresses #1966\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-16T13:56:53Z",
          "tree_id": "f54e5646b100e47abc289e200eab51841818024d",
          "url": "https://github.com/endavis/infrafoundry/commit/7eff26cc085963f3b87c070145bf18826ab837e0"
        },
        "date": 1797429460446,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 71.25937026158041,
            "unit": "iter/sec",
            "range": "stddev: 0.0007119149816006552",
            "extra": "mean: 14.033242173333537 msec\nrounds: 75"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10919.608240582374,
            "unit": "iter/sec",
            "range": "stddev: 0.000010722543574549035",
            "extra": "mean: 91.57837698641349 usec\nrounds: 12271"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "bf5ffc16dfab2e63cae23bdf6d33fa33eb4357a6",
          "message": "fix: read the console agent's own status, not the listing entry's (merges PR #1970, addresses #1966)\n\nThe NetApp Console's list-connectors entries carry two status fields. The\nentry's outer `status` reads \"active\" for every agent, even one whose VM\nis gone; the agent's real state is `agent.status` (\"active\", \"pending\"\nafter its VM is destroyed, \"inactive\" once disconnected). Both\nagents_at_address() copies read the outer field first, so every agent\nlooked active: the connector destroy waited until it timed out, and the\nontap-cluster agent selection could count a dead agent as active.\n\nBoth copies now prefer `agent.status` and fall back to the outer field\nonly when the agent has none. The connector destroy deletes pending and\ninactive agents directly and waits only on active ones (the Console UI\ndeletes a pending agent with the same call). Parity cases cover the\nnested shape.\n\nAddresses #1966\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-16T15:44:34Z",
          "tree_id": "25b5d4bebaad5ec4f270d168571f47cb9bfb63a8",
          "url": "https://github.com/endavis/infrafoundry/commit/bf5ffc16dfab2e63cae23bdf6d33fa33eb4357a6"
        },
        "date": 1797435912629,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 85.68245609842202,
            "unit": "iter/sec",
            "range": "stddev: 0.00050958168364478",
            "extra": "mean: 11.671000640449856 msec\nrounds: 89"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13546.026802671962,
            "unit": "iter/sec",
            "range": "stddev: 0.000006794793872258109",
            "extra": "mean: 73.82238456834807 usec\nrounds: 14723"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "e88555f112fa625eea7c672f6a4bbfc2dcb180b8",
          "message": "feat: name the console agent after its vm instead of default (merges PR #1971, addresses #1969)\n\nThe NetApp Console lists an agent under the `site` field of the\nsetup-portal/init registration body. `console_site` defaulted to\n\"default\", so every agent the blueprint registered was named\n\"default\" and agents could not be told apart.\n\n`console_site` now defaults to empty, which means `vm_name` (then\n\"default\" when there is none). An explicit `console_site` still wins.\nThe README documents the field, and that the Console has no rename\ncall, so a new name takes effect only at the next registration.\n\nAddresses #1969\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-16T16:39:13Z",
          "tree_id": "21e6513f709bed93772f5d92436feeb5f3fe0d97",
          "url": "https://github.com/endavis/infrafoundry/commit/e88555f112fa625eea7c672f6a4bbfc2dcb180b8"
        },
        "date": 1797439199131,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 46.848031684482024,
            "unit": "iter/sec",
            "range": "stddev: 0.00022474639265923358",
            "extra": "mean: 21.345613978724334 msec\nrounds: 47"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6259.195956855139,
            "unit": "iter/sec",
            "range": "stddev: 0.000015444088716677803",
            "extra": "mean: 159.76492937639844 usec\nrounds: 6655"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "93430e8a20ba254269b1c366e8df26b191137879",
          "message": "docs: fix the scoped-apply example flag in the renumbering guide (merges PR #1973, addresses #1972)\n\nThe \"re-plan after every phase\" section gave `--provider fw-b` as its\nscoped-apply example, but fw-b is a firewall name; `--provider` takes a\nprovider name. Use `--firewall fw-b`, the scoping a renumbering phase\nuses, and say the full plan runs with no scoping flag at all.\n\nAddresses #1972\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-16T17:18:32Z",
          "tree_id": "90eb892ebed1a96c5eecff64e562f34d539c2ec7",
          "url": "https://github.com/endavis/infrafoundry/commit/93430e8a20ba254269b1c366e8df26b191137879"
        },
        "date": 1797441556656,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 87.23986746712876,
            "unit": "iter/sec",
            "range": "stddev: 0.0016568971040184976",
            "extra": "mean: 11.462649234041898 msec\nrounds: 94"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12783.364235520896,
            "unit": "iter/sec",
            "range": "stddev: 0.000007285692722629103",
            "extra": "mean: 78.22666878420931 usec\nrounds: 13695"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "712073281be363fc287a5f3ccb88be1992adae65",
          "message": "feat: rerun a package's event handler with infra apply --run-handler (merges PR #1975, addresses #1974)\n\nA package's on_create and on_update handlers run only when an apply\ncreates or updates its resources. A step that depends on something\noutside the package, such as adding a cluster to the NetApp Console\nthrough a replaced Console agent, could not be rerun without recreating\nthe package.\n\n`foundry infra apply -p <package> --run-handler <name>` (repeatable)\nruns the named handler of that package after the apply, whether or not\nanything changed, with the context an apply gives it: resolved package\nvariables and secrets, config-repo paths, jumphost, the package's\nresources as targets and the apply's deployment ID.\n\n- Only on_create and on_update handlers can be run; `<event>:<name>`\n  picks one when a name is under both. An unknown, ambiguous or\n  non-runnable name fails before the lock and the plan, listing the\n  valid names.\n- `requires` does not gate a forced run, and the on_create ledger is\n  left alone.\n- A failure with continue_on_error false fails the apply.\n- The CLI previews the handlers before the confirmation prompt.\n\nAddresses #1974\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-16T17:45:03Z",
          "tree_id": "8e8132555651cde1a55b08575a9b94f71e99ca2a",
          "url": "https://github.com/endavis/infrafoundry/commit/712073281be363fc287a5f3ccb88be1992adae65"
        },
        "date": 1797443154706,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 83.79490509859356,
            "unit": "iter/sec",
            "range": "stddev: 0.00012760187989076848",
            "extra": "mean: 11.933899785713635 msec\nrounds: 84"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12199.819736773828,
            "unit": "iter/sec",
            "range": "stddev: 0.0000123104796820275",
            "extra": "mean: 81.9684242534918 usec\nrounds: 13895"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "47f1846e581669c9ae42999a334ea7275a2fa412",
          "message": "fix: send opnsense radvd entries under the key the controller expects (merges PR #1977, addresses #1976)\n\nCreating a radvd entry failed with a bare {'result': 'failed'}: the add\nand set payloads wrapped the record as {\"entry\": {...}}, while the radvd\ncontroller reads and writes it under \"entries\" (getEntry returns its\nrecord under that key). OPNsense's addBase/setBase answer a bare failure,\nwith no validations, when the POST lacks the expected key. Existing\nentries had only ever been adopted, so the add path had not run live.\n\nThe wrapper key is now one constant, \"entries\", for add and set, and a\nfailed add or update puts the response's validations in the error.\n\nAddresses #1976\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-16T19:02:30Z",
          "tree_id": "8da056d19c07836d0401edfd5bc5bae37f389a7b",
          "url": "https://github.com/endavis/infrafoundry/commit/47f1846e581669c9ae42999a334ea7275a2fa412"
        },
        "date": 1797447795073,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 84.87427563536785,
            "unit": "iter/sec",
            "range": "stddev: 0.0010221986380765055",
            "extra": "mean: 11.782132955056303 msec\nrounds: 89"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12801.760452456376,
            "unit": "iter/sec",
            "range": "stddev: 0.00000704930998774529",
            "extra": "mean: 78.11425652853254 usec\nrounds: 13441"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "81c2bf8be08ff854a5577ddad832c610871a377f",
          "message": "feat: let the k3s-cluster proxmox provider set the cloud-init snippet storage (merges PR #1979, addresses #1978)\n\nThe Proxmox VMs of the k3s-cluster blueprint never set\ncloud_init_snippets_storage, so their cloud-init snippet files always\nwent to the provider default datastore (stor01). A Proxmox cluster\nwithout that storage could not use the blueprint.\n\nAdd the cloud_init_snippets_storage input (default \"\", the provider\ndefault), as service-vm has it, and render it on the server and every\nagent VM only when it is set. README gains the input.\n\nAddresses #1978\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-16T19:40:44Z",
          "tree_id": "a8fdeb1b3ca4a753c5bc06bee7e34c6dbfc69020",
          "url": "https://github.com/endavis/infrafoundry/commit/81c2bf8be08ff854a5577ddad832c610871a377f"
        },
        "date": 1797450088470,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 61.974987727741635,
            "unit": "iter/sec",
            "range": "stddev: 0.0004692231286114053",
            "extra": "mean: 16.13554171875009 msec\nrounds: 64"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9300.590130247148,
            "unit": "iter/sec",
            "range": "stddev: 0.000012147694776409477",
            "extra": "mean: 107.5200590495677 usec\nrounds: 10669"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "fccb44c56e7d35cf31294ccd0e478119ad4f1d93",
          "message": "fix: skip the selinux xattr when restoring a restic backup (merges PR #1981, addresses #1980)\n\nOn SELinux-enforcing nodes restic restores the files, then cannot reset\nsecurity.selinux on them, counts each as an error and exits non-zero:\nthe restore Job fails and the workload stays at 0 replicas although\nthe data is on the volume.\n\nThe restore Job now always passes --exclude-xattr security.selinux (an\nSELinux label belongs to the host the file is restored on), and the\nrestore: block takes an optional exclude_xattrs list for more patterns,\neach quoted and not repeated.\n\nAddresses #1980\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-16T21:03:38Z",
          "tree_id": "b8d7346a091d62f5ecba892cc90ee5b3769757b0",
          "url": "https://github.com/endavis/infrafoundry/commit/fccb44c56e7d35cf31294ccd0e478119ad4f1d93"
        },
        "date": 1797455076265,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 43.16850607288397,
            "unit": "iter/sec",
            "range": "stddev: 0.002314221720805746",
            "extra": "mean: 23.1650360638295 msec\nrounds: 47"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6344.367748906088,
            "unit": "iter/sec",
            "range": "stddev: 0.000011180058606788588",
            "extra": "mean: 157.62011906898405 usec\nrounds: 6702"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "51f6ea7838bc6e48d9ebb9eaa1e17530b8def91b",
          "message": "fix: delete restore jobs kept from failed runs after a successful restore (merges PR #1983, addresses #1982)\n\nA failed restore Job is kept for inspection, and nothing removed it\nlater: its pod still mounted the workload's claim, so deleting the\nworkload's resources hung on the PVC's pvc-protection finalizer and\nthen on the namespace.\n\nEvery Job the restore builds now carries an infrafoundry/restore-kind\nlabel (restore or snapshots), and the client can list Jobs by selector.\nAfter a restore succeeds, the restorer deletes the earlier restore Jobs\nof the same backup (kind restore, or for Jobs without the label a name\nwith the restore prefix), skipping the current one; a deletion error\nnever fails the restore. A failed restore still keeps its Job.\n\nAddresses #1982\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-16T21:51:45Z",
          "tree_id": "ea1410ae52b6ed0022c3afdd117906e3868446ab",
          "url": "https://github.com/endavis/infrafoundry/commit/51f6ea7838bc6e48d9ebb9eaa1e17530b8def91b"
        },
        "date": 1797457960176,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 45.89647820444504,
            "unit": "iter/sec",
            "range": "stddev: 0.00044219700098550787",
            "extra": "mean: 21.788164127659602 msec\nrounds: 47"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 5891.5808933224125,
            "unit": "iter/sec",
            "range": "stddev: 0.000021979513211896802",
            "extra": "mean: 169.7337298947065 usec\nrounds: 6553"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "fafae0148bb162b02ed5b6a1518748788f664c11",
          "message": "fix: read secret-store host keys and certificates only for packages in scope (merges PR #1985, addresses #1984)\n\nA scoped command (-P, --cluster, --firewall, --device, -p, -r) and\nprovider kubernetes restore now set a process-wide scope. Resource loading\noverlays vault SSH host keys and ACME certificate entries only for packages\nthe scope covers, so a command that touches none of them never contacts the\nsecret store. Unscoped commands behave as before.\n\nAddresses #1984\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-16T22:21:27Z",
          "tree_id": "d22c51228109d1a802f240b303f49dbb91f2f721",
          "url": "https://github.com/endavis/infrafoundry/commit/fafae0148bb162b02ed5b6a1518748788f664c11"
        },
        "date": 1797459758209,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 83.11730650626794,
            "unit": "iter/sec",
            "range": "stddev: 0.00009337205489983369",
            "extra": "mean: 12.031188714285264 msec\nrounds: 84"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13278.441959457088,
            "unit": "iter/sec",
            "range": "stddev: 0.000005172543153682673",
            "extra": "mean: 75.31004036868846 usec\nrounds: 14318"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "3df8366fb0d2a85c7057447b42a0f18c300f0892",
          "message": "feat: run a kubernetes workload backup on demand with provider kubernetes backup (merges PR #1987, addresses #1986)\n\nRuns a backup CronJob once as a one-off Job built from its job template,\nwaits for it and prints the id of the new snapshot, found by comparing the\nsnapshot list before and after. Never reads the secret store; supports\n--cluster, --dry-run and --yes. A failed Job is kept with its log tail;\na success deletes it and earlier kept backup Jobs. Docs add a runbook for\nmoving a workload to another cluster.\n\nAddresses #1986\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-16T22:38:58Z",
          "tree_id": "c964036a0e739452b7123bdb966ddf5de182df83",
          "url": "https://github.com/endavis/infrafoundry/commit/3df8366fb0d2a85c7057447b42a0f18c300f0892"
        },
        "date": 1797460779865,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 96.38330243591224,
            "unit": "iter/sec",
            "range": "stddev: 0.000571528494328426",
            "extra": "mean: 10.37524109183669 msec\nrounds: 98"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13079.87040268614,
            "unit": "iter/sec",
            "range": "stddev: 0.000008085134809827834",
            "extra": "mean: 76.45335689217805 usec\nrounds: 14248"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "cf1bc5559d830e2755e03def25fce61ff4ce2bdf",
          "message": "fix: keep the failed pod and its log when a kubernetes backup Job fails (merges PR #1989, addresses #1988)\n\nThe backup Job copied the CronJob template's restartPolicy. With OnFailure\nand backoffLimit 0 the Job controller deleted the pod after the first\ncontainer exit, so no log survived. The Job now always runs with\nrestartPolicy Never, and a failure names the Job's failure condition and\nsays so when the log cannot be read.\n\nAddresses #1988\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-16T22:55:36Z",
          "tree_id": "62237165828ffe9f6297edda82c5aa372f826c2c",
          "url": "https://github.com/endavis/infrafoundry/commit/cf1bc5559d830e2755e03def25fce61ff4ce2bdf"
        },
        "date": 1797461781398,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 45.64478348547426,
            "unit": "iter/sec",
            "range": "stddev: 0.0002681532688277521",
            "extra": "mean: 21.90830854347758 msec\nrounds: 46"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 5762.406404267735,
            "unit": "iter/sec",
            "range": "stddev: 0.0000288932051790552",
            "extra": "mean: 173.53861040751713 usec\nrounds: 6553"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "c57d121995a541533e396e05f36651a551bfe0fd",
          "message": "fix: stop kubernetes restores leaving a stale restic lock (merges PR #1991, addresses #1990)\n\nThe restore script piped restic ls into grep -q, which exits on its first\nmatch; restic was killed by SIGPIPE before removing its repository lock, so\nthe next restic forget --prune failed. Both restic ls calls now run with\n--no-lock, like the snapshot-listing Job.\n\nAddresses #1990\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-16T23:09:11Z",
          "tree_id": "2c2fd18a17eb2ea349f1bd25127e112e9cf58f44",
          "url": "https://github.com/endavis/infrafoundry/commit/c57d121995a541533e396e05f36651a551bfe0fd"
        },
        "date": 1797462605982,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 81.41153002529151,
            "unit": "iter/sec",
            "range": "stddev: 0.00043538688862705747",
            "extra": "mean: 12.283272402439035 msec\nrounds: 82"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12912.299356850423,
            "unit": "iter/sec",
            "range": "stddev: 0.00000494441324057102",
            "extra": "mean: 77.44554028399791 usec\nrounds: 14013"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "c14a904353b187953cec72063b52acf2b4080857",
          "message": "feat: let k3s-cluster give pods a resolv.conf without the node's LAN search domain (merges PR #1995, addresses #1994)\n\nNew input k3s_pod_dns_search (default | none). With none, the Proxmox\nvariant gets an after_apply k3s-dns handler that writes a resolv.conf\nfrom the node's nameservers with no search line, points the kubelet at it\nthrough a config.yaml.d drop-in, restarts k3s node by node and restarts\nCoreDNS; the OCI variant drops its search list. Opt-in; default unchanged.\n\nAddresses #1994\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-17T10:42:10Z",
          "tree_id": "788e0e37fa47f84d4c8ab03c8c22dea85d362cd3",
          "url": "https://github.com/endavis/infrafoundry/commit/c14a904353b187953cec72063b52acf2b4080857"
        },
        "date": 1797504180903,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 64.63333903379815,
            "unit": "iter/sec",
            "range": "stddev: 0.0010701879409378378",
            "extra": "mean: 15.471891363636322 msec\nrounds: 66"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10678.614881023062,
            "unit": "iter/sec",
            "range": "stddev: 0.000007103991246689483",
            "extra": "mean: 93.64510389611459 usec\nrounds: 11319"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "a58d407dde3469e26f1b2fa3a8020c50ae7fc088",
          "message": "fix: delete kept backup and restore jobs when destroying a kubernetes workload (merges PR #1996, addresses #1992)\n\n* fix: delete kept backup and restore jobs when destroying a kubernetes workload\n\nA failed backup or restore keeps its Job for inspection. Its pod holds the\nPVC protection finalizer, so a destroy hung on the PVC. Add an optional\nProviderBase.prepare_destroy hook, called per provider batch before the\nrunner destroy, and implement it for kubernetes: delete the Jobs labelled\ninfrafoundry/restore-kind in the namespaces being destroyed. Unlabelled Jobs\nare left alone and failures only warn.\n\nAddresses #1992\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\n* fix: name the pods still mounting a pvc a kubernetes destroy waits on\n\nAfter deleting the Jobs InfraFoundry kept, prepare_destroy now lists the\npods in the destroyed namespaces that mount a PVC being destroyed and warns\nwith each PVC and pod, so a hand-made pod holding the claim is named instead\nof the destroy silently waiting. Nothing is deleted; list failures only warn.\n\nAddresses #1992\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-17T15:47:58Z",
          "tree_id": "cfe899c424e3e7c7b8d06ddf8c35a7412b846152",
          "url": "https://github.com/endavis/infrafoundry/commit/a58d407dde3469e26f1b2fa3a8020c50ae7fc088"
        },
        "date": 1797522525693,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 71.72994532617875,
            "unit": "iter/sec",
            "range": "stddev: 0.0010048200378864499",
            "extra": "mean: 13.941178896103764 msec\nrounds: 77"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 11678.16880969978,
            "unit": "iter/sec",
            "range": "stddev: 0.000008361981042927796",
            "extra": "mean: 85.62986340541757 usec\nrounds: 13185"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "898c920a993cd88043b312b1a2be7b43f2b0d252",
          "message": "docs: list the operator in ts_cleanup_devices in the k3s redeploy runbook (merges PR #1997, addresses #1993)\n\nThe operator is removed with its Helm release, so it cannot log out its own\ntailnet device. Tell the runbook to list the operator and each ingress proxy\nin ts_cleanup_devices before the destroy, expect only the proxy devices to\ngo at step 2, and confirm the cleanup output at step 3. Cross-link the\ntailscale provider docs and the k3s-cluster blueprint README.\n\nAddresses #1993\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-17T15:54:22Z",
          "tree_id": "b6356be79c5123359b168d321c094b01cc7b1945",
          "url": "https://github.com/endavis/infrafoundry/commit/898c920a993cd88043b312b1a2be7b43f2b0d252"
        },
        "date": 1797522923358,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 65.36861895596135,
            "unit": "iter/sec",
            "range": "stddev: 0.00020080803149356933",
            "extra": "mean: 15.297860287880598 msec\nrounds: 66"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10097.029499895141,
            "unit": "iter/sec",
            "range": "stddev: 0.000016885184942904265",
            "extra": "mean: 99.03902925215631 usec\nrounds: 11247"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "552e7c4ce69a100d16251343b0f9967b6cdd331d",
          "message": "docs: update the k3s redeploy and workload-move runbooks (merges PR #1999, addresses #1998)\n\nRedeploy runbook: regenerate public-only host keys before re-applying the\ncluster, make \"Why the order matters\" match step 2 on the operator's own\ndevice, replace the stale #1776 note, and explain a destroy waiting on a\nPVC.\n\nMove runbook: add a pod DNS check on the target cluster that links\nk3s_pod_dns_search.\n\nBackup section: add a troubleshooting note on stale restic locks.\n\nAddresses #1998\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-17T16:18:17Z",
          "tree_id": "deb15ec9b04ca8d04dd81af4222a585650aa5d18",
          "url": "https://github.com/endavis/infrafoundry/commit/552e7c4ce69a100d16251343b0f9967b6cdd331d"
        },
        "date": 1797524341850,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 59.827391394811954,
            "unit": "iter/sec",
            "range": "stddev: 0.0011103970942363873",
            "extra": "mean: 16.7147518333336 msec\nrounds: 66"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9540.70924723864,
            "unit": "iter/sec",
            "range": "stddev: 0.000017390355615465485",
            "extra": "mean: 104.81401058201509 usec\nrounds: 12096"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "206a4145c1fd74645493f43f761d446d830910c6",
          "message": "fix: fill kea auto_collect subnets' router and dns from the interface address (merges PR #2002, addresses #2001)\n\nA Kea DHCPv4 subnet added through the API with auto_collect: true kept\nempty router and DNS options, because OPNsense fills them only on a GUI\nsave. Clients got leases with no default route.\n\nThe subnet manager now reads interfaces.assignments as sibling resources.\nFor an auto_collect subnet that leaves routers or dns_servers out, it\nfills them with the static IPv4 address of the subnet's interface. The\ninterface is the one named by `interface:`, or else the one whose static\nnetwork contains the subnet. The address comes from config, or from the\nlive interface when config leaves the interface unmanaged. When the\naddress is unknown, not static, or outside the subnet, the options stay\nempty and the plan warns. A subnet left empty by an earlier add is\nrepaired by one update, and a filled one shows no drift.\n\nAddresses #2001\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-17T19:32:51Z",
          "tree_id": "7cd8344c0f8adfa0d02b20b3206c66fa5513467a",
          "url": "https://github.com/endavis/infrafoundry/commit/206a4145c1fd74645493f43f761d446d830910c6"
        },
        "date": 1797536020519,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 45.913610099076905,
            "unit": "iter/sec",
            "range": "stddev: 0.0002603900310527167",
            "extra": "mean: 21.78003423913087 msec\nrounds: 46"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6251.322971740156,
            "unit": "iter/sec",
            "range": "stddev: 0.000011141830894062679",
            "extra": "mean: 159.96613909097613 usec\nrounds: 6600"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "87c71533313505d2312a5eae970988abb4adb205",
          "message": "chore: synchronize with pyproject-template e543f1d (merges PR #2004, addresses #2003)\n\nSyncs the following template improvements:\n- endavis/pyproject-template#1388 (--print-template on doit issue_create and pr_create)\n- endavis/pyproject-template#1389 (create-issue skill)\n- endavis/pyproject-template#1390 (create-pr skill)\n- endavis/pyproject-template#1392 (drop the raw issue-creation example from CONTRIBUTING.md)\n- endavis/pyproject-template#1393 (isolate the click context per test in tests/conftest.py)\n- endavis/pyproject-template#1394 (block name-based and broadcast process kills in the hook)\n- endavis/pyproject-template#1397 (extra doit naming targets from pyproject.toml)\n- endavis/pyproject-template#1399, #1401 (accepted equivalent mutants)\n- dev and security dependency floor bumps\n\nLocal adaptations:\n- infra moves from NAMING_TARGETS in tools/doit/naming.py to\n  [tool.pyproject-template.doit-naming].extra-targets; naming.py now\n  matches upstream.\n- mutation.yml gathers survivor diffs in each shard and the merge job\n  combines them for the report job.\n\nSkipped: the full-matrix all_os change (ci.yml and its tests; CI is\nLinux-only, ADR-0001) and codeql.yml (already current).\n\nAddresses #2003\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfWMQqDGXKm9wb7GeF\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-17T20:15:16Z",
          "tree_id": "fc1f2ac8415832422f5585f6b9d56beb253277d0",
          "url": "https://github.com/endavis/infrafoundry/commit/87c71533313505d2312a5eae970988abb4adb205"
        },
        "date": 1797538575926,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 44.45083657983881,
            "unit": "iter/sec",
            "range": "stddev: 0.0023903590077381087",
            "extra": "mean: 22.49676444680372 msec\nrounds: 47"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6362.6645462097795,
            "unit": "iter/sec",
            "range": "stddev: 0.000010762291325179795",
            "extra": "mean: 157.1668587487764 usec\nrounds: 6676"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "90ccd771ddc9eb811202394fc22dc7b83271f909",
          "message": "feat: move dhcp hosts onto their new leases when a subnet is renumbered (merges PR #2005, addresses #2000)\n\n* feat: move dhcp hosts onto their new leases when a subnet is renumbered\n\nWhen a Kea DHCPv4 subnet's CIDR changes, infra plan and apply now list\nthe subnet's live leases and reservations.\n\nWith restart_guests_on_renumber: true on the new subnet, the apply\nreboots the running Proxmox guests whose MACs held those leases, and\nwaits up to 300 s until each holds its reservation. The orchestrator\nowns this cross-provider step, through two optional ProviderBase hooks\n(restart_dhcp_guests on Proxmox, dhcp_lease_mismatches on OPNsense).\n\nAfter any apply that changed Kea subnets or reservations, a reserved MAC\nholding a non-reserved address is reported as a warning. The renumbering\nguide documents lowering valid_lifetime before a cutover, for hosts that\nare not Proxmox guests. Kea is already reconfigured once per apply.\n\nADR-0058 records the decision.\n\nAddresses #2000\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\n* fix: restart only reserved dhcp clients and sanitize lease text\n\nOnly MACs with a Kea reservation, which is operator-declared config, are\neligible for the opt-in guest restart. A client on the renumbered subnet\ncan claim any MAC in its lease, so a lease alone no longer leads to a\nreboot. The plan names exactly the MACs that will be rebooted and counts\nthe pool-only clients, which rebind by lease expiry. Leases whose hwaddr\nis not a well-formed MAC are ignored.\n\nLease-derived text (hostname, address, MAC) is stripped of control\ncharacters, capped at 63 characters and escaped for Rich markup before\nit reaches a warning.\n\nAddresses #2000\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\n* fix: log unreadable guest configs as a count only\n\nThe restart lookup no longer logs a guest's kind, id or the API error\ntext when its config cannot be read; it logs how many configs were\nunreadable. Values read through the authenticated client stay out of\nthe log.\n\nAddresses #2000\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-18T08:39:00Z",
          "tree_id": "2bcb71c66dc4e0365f66d9c33a82c216c77094ad",
          "url": "https://github.com/endavis/infrafoundry/commit/90ccd771ddc9eb811202394fc22dc7b83271f909"
        },
        "date": 1797583200505,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 44.31309853843948,
            "unit": "iter/sec",
            "range": "stddev: 0.00023432311427160378",
            "extra": "mean: 22.566690955554552 msec\nrounds: 45"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6153.370975454309,
            "unit": "iter/sec",
            "range": "stddev: 0.000011349329885334062",
            "extra": "mean: 162.51254864837222 usec\nrounds: 6547"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "f1d8c9e9ffb02b8c76af06c370c057daa2d2c731",
          "message": "fix: apply a kea subnet valid_lifetime when the live value is empty (merges PR #2007, addresses #2006)\n\nThe plan skipped valid_lifetime whenever the live value was empty, a rule\nmade for firmware that left the key out of getSubnet. Current firmware\nreturns the key, empty when unset, so a configured lifetime was never\nwritten to an existing subnet and the plan reported no change.\n\nCompare the field whenever the response contains the key, for DHCPv4 and\nDHCPv6. It is still skipped when the key is absent.\n\nAddresses #2006\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-18T09:52:06Z",
          "tree_id": "34cf96cb8c97a202094df5a605498e842410f6d5",
          "url": "https://github.com/endavis/infrafoundry/commit/f1d8c9e9ffb02b8c76af06c370c057daa2d2c731"
        },
        "date": 1797587576928,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 91.72341564754342,
            "unit": "iter/sec",
            "range": "stddev: 0.0004074534718614189",
            "extra": "mean: 10.902341489795823 msec\nrounds: 98"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13228.274915757454,
            "unit": "iter/sec",
            "range": "stddev: 0.000003222798678324868",
            "extra": "mean: 75.59564692814217 usec\nrounds: 14405"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "57c36bbfbddbedb70247028ca1f571d6bfafe36c",
          "message": "chore: synchronize with pyproject-template 506664a (merges PR #2016, addresses #2014)\n\n* chore: synchronize with pyproject-template 506664a\n\nSyncs the template from e543f1d to 506664a. Takes these template improvements:\n- endavis/pyproject-template#1476, #1494, #1498, #1501 (three-way sync check, removed-file report)\n- endavis/pyproject-template#1493, #1495, #1497, #1507 (versioned repository settings file and checks)\n- endavis/pyproject-template#1496, #1499, #1500, #1504, #1506 (command hook split into command_hook/)\n- endavis/pyproject-template#1434-#1440 (command hook fixes, launcher on every host, env-file guard)\n- endavis/pyproject-template#1410, #1444, #1445, #1456 (breaking-change footer, release and dependabot gates)\n- endavis/pyproject-template#1412, #1421, #1465 (pre-commit mypy entry, pyproject-fmt classifiers, tests package path)\n- endavis/pyproject-template#1432, #1433, #1463, #1474, #1477-#1484 (tooling fixes, --keep-branch, gh login cache)\n- endavis/pyproject-template#1470, #1472, #1473, #1485, #1490-#1492 (tests and docs)\n\nLocal decisions (plan and amendment on #2014):\n- pytest pythonpath is [\".\", \"tests\"]; addopts drops -v\n- commitizen bump_pattern and bump_map removed\n- mypy ignores the bare-imported test helpers doc_scan, hook_loader, skill_doc\n- .github/repo-settings.toml matches the live settings, except vulnerability_alerts = \"enabled\"\n- unused noqa ANN401 stripped from the repo settings tooling (pyproject-template#1508)\n- .copilot/commands/ removed (retired commands)\n- tests/test_workflow_scripts.py and tests/test_workflow_gates.py not adopted (#2015)\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sdyyWxVq6HCguTK7zX\n\n* fix: install the griffe command in breaking-change detection\n\nThe synced workflow runs griffe from uv.lock, where it arrived through\nmkdocstrings[python]. mkdocstrings-python 2.0.3 depends on griffelib, which\nships no griffe command, so the job failed with \"Failed to spawn: griffe\".\nInstall the CLI in its own step until the template fixes it\n(endavis/pyproject-template#1513).\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sdyyWxVq6HCguTK7zX\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T09:48:09Z",
          "tree_id": "15f5d1099d098c52a5106532b4d1734e48d28758",
          "url": "https://github.com/endavis/infrafoundry/commit/57c36bbfbddbedb70247028ca1f571d6bfafe36c"
        },
        "date": 1797846543730,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 43.96028866275438,
            "unit": "iter/sec",
            "range": "stddev: 0.0007205652817272234",
            "extra": "mean: 22.747803311111014 msec\nrounds: 45"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6228.899093468545,
            "unit": "iter/sec",
            "range": "stddev: 0.000009896446909224459",
            "extra": "mean: 160.54201312212183 usec\nrounds: 6630"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "23869fbf8f15aeb870ab1bb1c38ff626f502b9c9",
          "message": "fix: raise on rejected opnsense writes in vlan, alias, cron, unbound and kea (merges PR #2021, addresses #2010)\n\n* fix: raise on rejected opnsense writes in vlan, alias, cron, unbound and kea\n\nOPNsense answers a write that fails model validation with HTTP 200 and\n{\"result\": \"failed\", \"validations\": {...}}. The vlan, alias, cron_jobs,\nunbound_forward, unbound_host_alias and unbound_host_override services\nand the Kea service's update, delete and reconfigure calls did not check\nfor it, so a rejected write was counted as applied. Call\nraise_on_failed_write in each of them so an APIError carries the\nvalidation details.\n\nAddresses #2010\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n* fix: raise on a failed status reply from opnsense reconfigure calls\n\nReconfigure endpoints answer {\"status\": \"failed\"} rather than\n{\"result\": \"failed\"}, so the reconfigure checks added for #2010 never\nfired. Make raise_on_failed_write raise on either form, and drop the\nhand-written status checks in source_nat, hostdiscovery and hasync\nsettings that it now covers.\n\nAddresses #2010\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T10:08:59Z",
          "tree_id": "578e9a70e93dc71890a81380fdc1e0139a8ee100",
          "url": "https://github.com/endavis/infrafoundry/commit/23869fbf8f15aeb870ab1bb1c38ff626f502b9c9"
        },
        "date": 1797847813599,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 56.988799819285845,
            "unit": "iter/sec",
            "range": "stddev: 0.0012859185970766397",
            "extra": "mean: 17.547307596774225 msec\nrounds: 62"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9655.592441503302,
            "unit": "iter/sec",
            "range": "stddev: 0.000008361881188588059",
            "extra": "mean: 103.56692311303766 usec\nrounds: 10652"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "098b6dc09232e5ce054b30c3efcded714ba713f9",
          "message": "fix: fail infra apply --parallel when a provider fails (merges PR #2022, addresses #2009)\n\napply_parallel swallowed provider failures as error entries, so later\nbatches still ran, the deployment was recorded as completed and the CLI\nexited 0. The running batch now finishes, no later batch starts, and a\nDeploymentError naming every failed provider is raised. Resources the\nbatch applied stay recorded, the orchestrator marks the deployment\nfailed and the CLI exits non-zero. An abort from an event handler is\nre-raised unchanged, as on the serial path.\n\nTwo executor tests asserted the old error-entry behavior and now assert\nthe raised error.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T10:17:50Z",
          "tree_id": "977120c42a94895967bfaf528c6e029cc05222ca",
          "url": "https://github.com/endavis/infrafoundry/commit/098b6dc09232e5ce054b30c3efcded714ba713f9"
        },
        "date": 1797848327302,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 83.08511728727512,
            "unit": "iter/sec",
            "range": "stddev: 0.0004038661748805562",
            "extra": "mean: 12.035849892856257 msec\nrounds: 84"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13035.454884922396,
            "unit": "iter/sec",
            "range": "stddev: 0.0000055212266421888905",
            "extra": "mean: 76.71385531445176 usec\nrounds: 14141"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "1bb095a64fa2746f0a4ef482eb6b61bb5b3ce920",
          "message": "fix: fail infra doctor when a validator crashes (merges PR #2023, addresses #2012)\n\nfix: fail infra doctor and plan when a validator crashes\n\nA crash in a provider's connectivity or reference validation was printed\nbut never added to the report, so infra doctor passed the provider and\nexited 0. The offline validation that infra plan runs recorded a crash\nonly as a warning, so a crashed validator did not stop the plan.\n\nBoth now add an error-severity check naming the validation and the\nexception, scrubbed with scrub_message so a URL credential or secret\nvalue is not stored or printed. A crash in the offline validation now\nblocks plan and apply, and is returned as an error by the config-editing\ncommands. ADR 0023 and the validation docs are updated to match.\n\nTest fixtures that used a bare Mock resource had been hiding a crash in\nthe package-variable check behind the old warning; they now set\npackage_variables.\n\nAddresses #2012\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T10:24:13Z",
          "tree_id": "a1658bb9aaac021fae4b94420ad4d76a7a206496",
          "url": "https://github.com/endavis/infrafoundry/commit/1bb095a64fa2746f0a4ef482eb6b61bb5b3ce920"
        },
        "date": 1797848719971,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 63.67577847668642,
            "unit": "iter/sec",
            "range": "stddev: 0.0011988008475105607",
            "extra": "mean: 15.704558686567601 msec\nrounds: 67"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10546.779985662624,
            "unit": "iter/sec",
            "range": "stddev: 0.00000634576993789777",
            "extra": "mean: 94.815668987066 usec\nrounds: 11205"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "85d3df02323878104af1ff630f933c253bbe6258",
          "message": "fix: print decrypted secrets and json output without console formatting (merges PR #2024, addresses #2013)\n\n* fix: write decrypted secrets and machine-readable output without console formatting\n\nsecrets decrypt, infra security/test --output json, config show yaml/json\nand the mermaid graph outputs went through the Rich console, which strips\nbracketed text and wraps long lines at 80 columns. Write them byte for byte\nwith click.echo, and in json mode send the heading and status lines to\nstderr so stdout is valid JSON. Exit codes are unchanged.\n\nAddresses #2013\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n* fix: print empty json and yaml documents and keep chatter off stdout\n\ninfra test --output json with no resources and config show with a filter\nthat matches nothing now print the normal document with an empty result.\nThe stderr console sits behind one stderr_console helper. Dry-run diffs of\nconfig set and secrets set, the completion fallback script and a debug\ncredentials line no longer pass through the wrapping Rich console.\n\nAddresses #2013\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T10:30:05Z",
          "tree_id": "a7239e94684d49ea1c4b0957fe2b919c590cee6f",
          "url": "https://github.com/endavis/infrafoundry/commit/85d3df02323878104af1ff630f933c253bbe6258"
        },
        "date": 1797849057009,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 44.21765737732102,
            "unit": "iter/sec",
            "range": "stddev: 0.0019719117188259816",
            "extra": "mean: 22.61539980435269 msec\nrounds: 46"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6181.5325270020885,
            "unit": "iter/sec",
            "range": "stddev: 0.00000920267345217032",
            "extra": "mean: 161.77218119160793 usec\nrounds: 6529"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "4dae27fc36d3a68f37b9a5528c2c86b6060d7741",
          "message": "fix: report a failed drift check instead of no drift (merges PR #2030, addresses #2011)\n\n* fix: report a failed drift check instead of no drift\n\ndrift detect printed the success line and exited 0 when a provider's\ncheck failed or the provider was not registered. List those providers\nas not checked, skip the success line and exit 1; an offline transient\ninstance keeps exiting 0.\n\ndrift remediate no longer auto-applies when any provider could not be\nchecked, and applies only the providers that drifted. DRIFT_CHECK_COMPLETED\nnow carries a not_checked list.\n\nAddresses #2011\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n* fix: treat a failed plan as an unchecked drift result and keep remediation add-only\n\nA failed plan was read as no drift by the direct runners, the Terraform\nand Pulumi parsers and, through them, the drift detector. Each now\nreports parsed=False with the reason, and the detector enforces it for\nevery runner whenever the plan did not succeed. A plan skipped on\npurpose stays a success.\n\ndrift remediate now applies add-only, matching the add-only plan its\nthresholds were counted from, so pending deletes on direct-API\nproviders do not run past max_to_destroy.\n\nAddresses #2011\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T10:37:36Z",
          "tree_id": "98547a24f36a39ebf6d1c865d1dec31d30113a5a",
          "url": "https://github.com/endavis/infrafoundry/commit/4dae27fc36d3a68f37b9a5528c2c86b6060d7741"
        },
        "date": 1797849522197,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 84.48779722525686,
            "unit": "iter/sec",
            "range": "stddev: 0.00008856716746114031",
            "extra": "mean: 11.83602878571746 msec\nrounds: 84"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12714.061968866583,
            "unit": "iter/sec",
            "range": "stddev: 0.000009328292112069132",
            "extra": "mean: 78.65306952638258 usec\nrounds: 14081"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "7fcce26fa2b77f3277463708cf795dba2a120e00",
          "message": "fix: move only the package's terraform addresses in move-package with local state (merges PR #2031, addresses #2025)\n\n* fix: move only the package's terraform addresses in move-package with local state\n\nLocal state now goes through RemoteStateMover's address-by-address move,\nlike remote state. Only the package's addresses leave the source state and\nenter the target state, a pre-existing target state keeps its resources, an\naddress the target already holds stops the move before any change, and a\nfailed step raises and restores both states. Each local state's previous\ncontent is kept as terraform.tfstate.backup, restored on rollback.\n\nAddresses #2025\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n* fix: keep the file mode of moved local state\n\nNew local state files and backups written by a move are created with\nmode 0600 (never wider than the state they back up) and an existing\nfile keeps its own mode. Rollback restores both content and mode.\n\nAddresses #2025\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T10:47:41Z",
          "tree_id": "c30b0dee7b6e44cabb39c6e129aa2cf2b5b91f5a",
          "url": "https://github.com/endavis/infrafoundry/commit/7fcce26fa2b77f3277463708cf795dba2a120e00"
        },
        "date": 1797850116965,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 56.31681241372043,
            "unit": "iter/sec",
            "range": "stddev: 0.00019574789290687978",
            "extra": "mean: 17.7566868070177 msec\nrounds: 57"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 8681.051238399104,
            "unit": "iter/sec",
            "range": "stddev: 0.0000067148998517064825",
            "extra": "mean: 115.19342214876878 usec\nrounds: 9075"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "7e8c20b35ef53b1116c21672f2a5617a33e3d6f7",
          "message": "fix: plan, lock and check the commit in infra rollback (merges PR #2032, addresses #2026)\n\n* fix: plan, lock and check the commit in infra rollback\n\ninfra rollback to now follows the infra apply path: it refuses when the\nconfiguration repository is not at the commit recorded for the deployment\nor has uncommitted tracked changes, takes the environment lock, shows the\nplan, asks, re-checks the commit and applies. infra apply records the\nconfiguration commit, a deployment without one needs an interactive\nconfirmation, and a rollback leaves a single apply row that carries the\nrollback metadata.\n\nAddresses #2026\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n* fix: count untracked config files as uncommitted in the rollback commit check\n\nThe configuration loader reads any YAML under the environment directory, so\nan untracked, not ignored file is planned and applied like a committed one.\nRecording the commit and the rollback check now treat such files as\nuncommitted changes through one definition of clean, and the refusal lists\nthe files.\n\nAddresses #2026\n\nBREAKING CHANGE: `infra rollback to` refuses to run unless the configuration\nrepository is checked out, without uncommitted changes, at the commit recorded\nfor the deployment. A deployment without a recorded commit, which is every\ndeployment made before this change, always asks for confirmation, also with\n`--auto-approve`. `RollbackOrchestrator` takes `run_locked` and `read_checkout`\ninstead of `apply_orchestrator` and `get_current_user`.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T10:57:33Z",
          "tree_id": "59655a65790e4936f9aaead5d65f0b6f54420666",
          "url": "https://github.com/endavis/infrafoundry/commit/7e8c20b35ef53b1116c21672f2a5617a33e3d6f7"
        },
        "date": 1797850711226,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 63.359153587606905,
            "unit": "iter/sec",
            "range": "stddev: 0.00019954399636084626",
            "extra": "mean: 15.783039124998677 msec\nrounds: 64"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9058.25904650486,
            "unit": "iter/sec",
            "range": "stddev: 0.00003442986848459647",
            "extra": "mean: 110.3964895313798 usec\nrounds: 10651"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "e265f1855381a754670baef23fb313d593c62e19",
          "message": "fix: refuse to plan or apply when terraform's state is empty but resources are recorded (merges PR #2054, addresses #2028)\n\nWhen Terraform's state for a provider holds no resources while the state\ndatabase records active Terraform-managed resources for it, plan and apply\nnow stop with IF-STATE-006 before Terraform runs. The error names the\nprovider and the count and lists the ways out, ending in state prune. Drift\ndetection reports such a provider as not checked.\n\nOnly rows whose generated resource block would be created count, so\nproviders managed without Terraform, first deployments, destroyed or\npruned environments and imported resources are not refused. An empty\nremote state (no state file found) is told apart from a failed state list.\nA Terraform apply now reports resources it deleted so stale rows do not\ncause a later false refusal.\n\nAddresses #2028\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T11:09:26Z",
          "tree_id": "cc44dd324179e61504b5412e8c246c0f2f9414d4",
          "url": "https://github.com/endavis/infrafoundry/commit/e265f1855381a754670baef23fb313d593c62e19"
        },
        "date": 1797851425336,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 63.01756745524538,
            "unit": "iter/sec",
            "range": "stddev: 0.0013405246744364414",
            "extra": "mean: 15.86859094029919 msec\nrounds: 67"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10363.955930972006,
            "unit": "iter/sec",
            "range": "stddev: 0.00001087159729557696",
            "extra": "mean: 96.48825281199481 usec\nrounds: 11024"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "92eb5d4192c6834c84d0fed4e91e4cfba06236d0",
          "message": "fix: make secrets rotate work with sops and age (merges PR #2056, addresses #2027)\n\n* fix: make secrets rotate work with sops and age\n\nKey generation read the public key from a stderr line the installed\nage-keygen does not print. Rotation also overwrote .sops.yaml with one\nrule, rotated only top-level files and treated plain YAML as encrypted.\n\nRotation now plans first, stages sops rotate output outside the config\nrepo, verifies it, then swaps files and the governing .sops.yaml rule in\nplace. The public key comes from age-keygen -y, generated keys go to\n~/.infrafoundry/age-keys with mode 0600, every SOPS file under the\nenvironment (packages included) is covered, files governed by the same\nrule outside the environment are rotated and listed, and any failure\nrestores every file byte for byte. Help, docs and closing steps are\nupdated, including the warning that old git history stays readable with\nthe old key.\n\nExisting tests that asserted the old behavior were replaced or removed;\nnew tests use real sops and age with throwaway keys, plus mocked tests.\n\nBREAKING CHANGE: SecretsRotator no longer takes a provider argument and\nno longer has create_backup, restore_backup, update_sops_config or\nget_encrypted_files. Call SecretsRotator.plan() and rotate() instead; the\nCLI options of secrets rotate are unchanged.\n\nAddresses #2027\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n* fix: list what still depends on the old key after a secrets rotation\n\nA rotation now reports files whose SOPS data could not be read and\n.sops.yaml rules that still name the old key, reads multi-document YAML\nand unknown tags, and finishes a run that was interrupted before\n.sops.yaml was swapped. It skips the backups of earlier rotations, and it\nsays when other environments need the new key too.\n\nAddresses #2027\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T11:15:06Z",
          "tree_id": "3ea850860163a0673ecdaa6ecc1a85076e7f115c",
          "url": "https://github.com/endavis/infrafoundry/commit/92eb5d4192c6834c84d0fed4e91e4cfba06236d0"
        },
        "date": 1797851756996,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 89.30298259129536,
            "unit": "iter/sec",
            "range": "stddev: 0.0003028163938638755",
            "extra": "mean: 11.197834282608532 msec\nrounds: 92"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12684.27420596513,
            "unit": "iter/sec",
            "range": "stddev: 0.000004207861219391149",
            "extra": "mean: 78.83777847767769 usec\nrounds: 13335"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "56fae190dd0b3484c644e4b732005a7dfb5ad697",
          "message": "fix: make secrets init work with current age-keygen output (merges PR #2057, addresses #2055)\n\nsecrets init looked for a line that age-keygen no longer prints, so it\ncreated the key and then failed without a .sops.yaml. It now reads the\npublic key with age-keygen -y, through the helper that secrets rotate\nuses. A second run writes a missing .sops.yaml for the existing key, an\nexisting .sops.yaml is never overwritten, and a run whose public key\ncannot be read leaves no key behind.\n\nAddresses #2055\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T11:59:52Z",
          "tree_id": "3e0928fb3d73cf3abcb0272f82b6ca87d6c26c3f",
          "url": "https://github.com/endavis/infrafoundry/commit/56fae190dd0b3484c644e4b732005a7dfb5ad697"
        },
        "date": 1797854445723,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 65.46174122554238,
            "unit": "iter/sec",
            "range": "stddev: 0.00027115033124398456",
            "extra": "mean: 15.276098393939636 msec\nrounds: 66"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10454.149474612275,
            "unit": "iter/sec",
            "range": "stddev: 0.00000673162059235963",
            "extra": "mean: 95.65579700467102 usec\nrounds: 11084"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "04cadc24e312a29f4e51c8dfa7d41db03edcd188",
          "message": "fix: make every event handler failure follow continue_on_error (merges PR #2058, addresses #2035)\n\n* fix: make every event handler failure follow continue_on_error\n\nA handler failure stopped the workflow only when its result carried abort.\nA missing or non-executable script, a permission or OS error, a Python\nhandler that failed to import, lacked its function or raised, a webhook\nHTTP, URL, timeout or other error, and any exception a handler raised\nreturned success=False without abort. The apply went on and the failed\non_create work was recorded as done.\n\nBaseHandler.abort_on_failure now holds the rule (abort unless\ncontinue_on_error is set) and every handler failure result and the bus's\nraised-exception result take abort from it. A Python handler that returns\na failed EventResult without abort follows it too. The bus now runs\nsubscriber callbacks (audit, notifications, health) before it raises\nEventAbortedError, so an aborted event is still recorded. Subscribers stay\nnon-fatal: their exceptions are logged, never raised. Events that are not\nabortable, such as apply_failed and plan_failed, still ignore abort, so\nerror handling never hides the original error.\n\nAddresses #2035\n\nBREAKING CHANGE: a configured script, python or webhook event handler that\nfails for any reason now stops the workflow (and leaves an on_create\nobligation pending) unless it sets continue_on_error: true. Setups that\nrelied on a missing script, a failing webhook or a raising Python handler\nbeing ignored must add continue_on_error: true to those handlers.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n* fix: keep on_create pending for unbuildable handlers and name the header in webhook errors\n\nAn on_create handler whose config could not be built (unknown type, a\nmissing script, module or url) was logged and skipped, so the obligation\nwas recorded as done. Resource-level handlers now abort the apply with a\nclear message unless they set continue_on_error, and the obligation stays\npending. Handlers loaded from environment and package events are recorded\nwhen load_config cannot build them; the apply checks them, and the\nresource-level apply-time handlers, right after the resources load, before\nanything changes. Destroy handlers are not checked and the destroy path is\nunchanged.\n\nWebhook errors now name the header and never its value: a header value\nwith a line break is rejected before the request is sent, with the header\nnamed and the result following continue_on_error. An unexpected request\nerror reports only its exception type and the redacted URL, and the bus\ndoes the same when a webhook handler raises, in the result and the log.\n\nTests drive DeploymentExecutor with a real event bus and script handlers:\nthe apply raises, the obligation stays pending, the next apply runs the\nhandler once, and continue_on_error counts it as done, for resource and\npackage (serial and parallel) handlers.\n\nAddresses #2035\n\nBREAKING CHANGE: a configured script, python or webhook event handler that\nfails for any reason, or whose config cannot be built (unknown type,\nmissing script, module or url), now stops the workflow and leaves an\non_create obligation pending unless it sets continue_on_error: true. A\nfailing handler on drift_detected or policy_violation now stops that check\ntoo. Setups that relied on a missing script, a failing webhook, a raising\nPython handler or an invalid handler being ignored must add\ncontinue_on_error: true to those handlers or fix them.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n* test: check that apply refuses an unbuildable handler before it starts\n\nRuns the apply workflow with a real event bus and a handler of an unknown\ntype, declared on a resource or in the event configuration. The apply\nstops before the first event and before any provider is applied, unless\nthe handler sets continue_on_error.\n\nAddresses #2035\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T12:18:09Z",
          "tree_id": "cff744239f75f0b86fbaef71dab898e7b6016338",
          "url": "https://github.com/endavis/infrafoundry/commit/04cadc24e312a29f4e51c8dfa7d41db03edcd188"
        },
        "date": 1797855564405,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 92.17297273388127,
            "unit": "iter/sec",
            "range": "stddev: 0.00036236475321773433",
            "extra": "mean: 10.849167281250294 msec\nrounds: 96"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12949.134981784493,
            "unit": "iter/sec",
            "range": "stddev: 0.000004597834621068701",
            "extra": "mean: 77.22523561664133 usec\nrounds: 14044"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "a0ecf55919d41ed26d312c8c32e9fa1225986c0c",
          "message": "feat: detect opnsense drift through the api (merges PR #2059, addresses #2029)\n\n* feat: detect opnsense drift through the api\n\nOPNsenseDirectRunner is now DriftDetectable. infra drift detect plans each\nOPNsense provider instance add-only and read-only through the runner and\ncounts the adds and updates of the component diffs, instead of reading the\nTerraform scaffold, which holds no resources. A declared object that is\nmissing or different on the firewall is drift; a live managed object the YAML\ndropped is not, as for the other direct runners. A failed plan, such as an\nunreachable firewall, is a check that failed and the command exits 1.\n\nThe plan reads only. system.firmware with update: true reads the cached\nfirmware status on a drift run instead of starting a firmware check job.\n\nAmends ADR-0014 and ADR-0026, and updates the drift guide and the OPNsense\nprovider page. The test that asserted OPNsense keeps its Terraform path now\nasserts the direct runner is used.\n\nAddresses #2029\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n* fix: never update firmware in drift remediation and report unchecked firmware as not checked\n\nDrift remediation applies with a new skip_firmware_update keyword, threaded\nfrom DriftRemediator through Orchestrator.apply, the workflow and deployment\nexecutor to the OPNsense runner and SystemFirmwareManager. With it,\nsystem.firmware update: true starts no firmware check and no update, the run\nsays so, and plugins and settings are still applied. Types are no longer\ndeferred until an update: one the box cannot serve fails with its normal\nerror. The keyword defaults to False and is only forwarded when set, so\ninfra apply and infra apply --add-only behave as before.\n\nA drift plan no longer reports no drift for what it did not check. With\nupdate: true, a missing or erroring cached firmware status makes the provider\nnot checked, with the reason and a hint to run infra plan; so does a type\nthat would wait for the firmware update. The drift guide and the OPNsense\nprovider page describe both, and that a cached \"no update\" may be old.\n\nAddresses #2029\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T12:31:36Z",
          "tree_id": "2597e2fa7d8ac021075ac30f7500e05e5cf848e6",
          "url": "https://github.com/endavis/infrafoundry/commit/a0ecf55919d41ed26d312c8c32e9fa1225986c0c"
        },
        "date": 1797856348561,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 56.19871346079657,
            "unit": "iter/sec",
            "range": "stddev: 0.000153665150869914",
            "extra": "mean: 17.79400164912291 msec\nrounds: 57"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 8735.282081505204,
            "unit": "iter/sec",
            "range": "stddev: 0.000005562143927843928",
            "extra": "mean: 114.47827221484378 usec\nrounds: 9048"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "4ea9329cd6da0ccd3ef8ed6c5e64b7f655f9d9cf",
          "message": "fix: run opnsense reloads of applied components when a later one fails (merges PR #2060, addresses #2033)\n\n* fix: run the opnsense service reloads of applied components when a later one fails\n\nOPNsenseDirectRunner.apply collected the finalization hook keys of the\ncomponents it wrote and fired them only after every component succeeded.\nEvery earlier failure returned without them, so the stored configuration\nmatched the YAML, the next plan showed no change and the service kept\nrunning its old configuration.\n\nEvery exit of apply now goes through one finish step. It runs the reloads\nof the written components, then fails with the original error first; a\nfailing reload is appended and does not stop the others. The failed\ncomponent's own reload is held back (it may be half written) unless a\nwritten component shares the key. An unreachable firewall (transport\nerror or timeout) or a failed address cutover skips all reloads, and a\nreload that finds the box unreachable ends the run of reloads, so a dead\nfirewall costs one timeout. The HA sync is skipped after a failure.\n\nReloads that did not run stay owed. The runner returns them as\npending_reloads and the executor records them as reload_pending and\nreload_done rows in deployment_events, per provider instance, with no\nschema change. The next apply gets them back as the pending_reloads\nkeyword and runs them, and the HA sync, although the plan shows no\nchange. A failed result now carries the applied outcomes and released\nresources, so applied resources are recorded ACTIVE and released objects\nDELETED. A hook or post-apply error returns a failed result instead of\nraising. gateway, static route and virtual IP reconfigure now fail on a\nstatus of failed.\n\nAddresses #2033\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n* fix: hold back opnsense reloads that could activate half-written config\n\nAfter a failed component the runner now holds back the failed component's\nreload even when a written component shares it, and every reload an earlier\napply left owed. Both stay owed and run after the next successful apply.\n\nThe firewall rule, NAT rule and alias managers reload inside their own apply,\nso they name source_nat_apply in a new FAILURE_HOOK class variable: that hook\nreloads the whole packet filter and could load a partly written ruleset. It\nalso stays owed when one of them fails, so written rows that need no further\nchange still become active.\n\nResources are recorded as applied after a failed run only when the runner\nreports whole resources. A Terraform outcome is one object of a resource, so\nthat resource stays in ERROR.\n\nThe test that expected a shared reload to fire now expects it to be held back.\n\nAddresses #2033\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T12:39:33Z",
          "tree_id": "8a975a3ba0edc2aeb0a4e03c993208cc02d6763a",
          "url": "https://github.com/endavis/infrafoundry/commit/4ea9329cd6da0ccd3ef8ed6c5e64b7f655f9d9cf"
        },
        "date": 1797856820677,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 81.87507906955143,
            "unit": "iter/sec",
            "range": "stddev: 0.0004494798824506121",
            "extra": "mean: 12.213728662790269 msec\nrounds: 86"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13383.356918087124,
            "unit": "iter/sec",
            "range": "stddev: 0.000005214490624149514",
            "extra": "mean: 74.71966907260285 usec\nrounds: 14686"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "30a3ce7e0a2b13fe926682583fca64525f4582f9",
          "message": "fix: fail state backup when nothing was backed up (merges PR #2061, addresses #2039)\n\n`foundry state backup` exited 0 when the state database file was missing or\nthe backend was not SQLite, although nothing was backed up. It also named\n`....tar.gz` for the generated/ archive while `make_archive` wrote\n`....tar.tar.gz`, and it copied the database with `shutil.copy2`, which can\ntear a write that is in progress or miss the write-ahead log.\n\nChanges:\n- A missing database file or a non-SQLite backend now exits 1 with a message\n  that says nothing was backed up; for PostgreSQL it points to pg_dump.\n- The database is copied with SQLite's backup API from a read-only\n  connection, built under a temporary name and moved into place, so a failed\n  copy leaves no partial file. `state prune` and `state rename-env` share\n  this copy and get the same consistency.\n- The generated/ archive is named after the database backup and the name\n  printed is the one `make_archive` returned.\n- The command group help no longer promises a restore command; the CLI\n  reference documents the restore steps.\n\nTests that patched `shutil.copy2` or fed a non-SQLite file to the copy now\nuse real SQLite databases, since the copy no longer goes through `copy2`.\n\nBREAKING CHANGE: `foundry state backup` now exits 1 instead of 0 when the\nstate database file is missing or the state backend is not SQLite. Scripts\nthat relied on a zero exit code must handle the error, and a PostgreSQL state\ndatabase must be backed up with pg_dump.\n\nAddresses #2039\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T12:45:25Z",
          "tree_id": "a933d1f1ef76825388510f6c13c33bc2a44475f3",
          "url": "https://github.com/endavis/infrafoundry/commit/30a3ce7e0a2b13fe926682583fca64525f4582f9"
        },
        "date": 1797857177476,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 65.25679331746258,
            "unit": "iter/sec",
            "range": "stddev: 0.00019798689630144752",
            "extra": "mean: 15.324075075757698 msec\nrounds: 66"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10179.704839264934,
            "unit": "iter/sec",
            "range": "stddev: 0.0000111449779032206",
            "extra": "mean: 98.23467534567622 usec\nrounds: 11138"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "ea9ed9c8485516ab3c47a869c6176e47eef4fdad",
          "message": "fix: report a confirmed openwrt apply as applied when the connection drops (merges PR #2062, addresses #2038)\n\nAfter `uci confirm` succeeded the playbook destroys its rpcd session, and that\ntask ignored a failure but not a lost connection. A lost connection there made\nthe run fail although the device had kept the change, so the change was not\nrecorded as applied.\n\nMeasured with the installed Ansible 2.22 against an unreachable documentation\naddress: without `ignore_unreachable` an unreachable task does not run the\nrescue (the host is dropped and the run exits 4), so the issue's rollback\nmessage was not reproducible for that task; the failure report and the missing\n\"applied\" record were. With `ignore_unreachable` the host stays in the play and\nlater tasks see `unreachable: true` in the registered result.\n\nChanges:\n- destroy-session ignores a lost connection, since the change is confirmed.\n- confirm ignores a lost connection too, then records `infrafoundry_confirmed`\n  when it got through, and otherwise fails with a distinct \"result unknown\"\n  message that is not the rollback marker and is not reported as confirmed.\n- The rescue reports the rollback marker only when the device did not\n  confirm, and a failure after a confirm says the device kept the change.\n- The result parser no longer counts a lost connection in the apply,\n  destroy-session and remove-helper steps as a failure, because the playbook\n  runs them with `ignore_unreachable` and checks the outcome itself. The apply\n  step has the same problem when a management address change drops the\n  connection.\n\nAddresses #2038\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T12:51:36Z",
          "tree_id": "74a478582e9b47f59829b3a88dfc894b8ffb8ff8",
          "url": "https://github.com/endavis/infrafoundry/commit/ea9ed9c8485516ab3c47a869c6176e47eef4fdad"
        },
        "date": 1797857556399,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 54.48111699294006,
            "unit": "iter/sec",
            "range": "stddev: 0.001016550200802085",
            "extra": "mean: 18.354983436363558 msec\nrounds: 55"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 8602.854336683118,
            "unit": "iter/sec",
            "range": "stddev: 0.00000765412927648828",
            "extra": "mean: 116.24048959377778 usec\nrounds: 8985"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "336321b2418c965122eb517b326c21e87c0634d4",
          "message": "fix: compare the enabled flag of opnsense interface assignments (merges PR #2063, addresses #2042)\n\nThe enabled flag of an interface assignment was sent on every write but never\ncompared, so changing only enabled in YAML planned nothing, and an interface\nthat was disabled by hand was not reported.\n\nThe live flag is read from the enable element of the interface's config.xml node\n(interfacesInfo) or the enable field of the controller's searchItem row; an\ninterface without the element is disabled. When neither is returned the live\nvalue is unknown: the plan prints a warning and shows no enabled difference.\nAn enabled change is no longer taken for an address-only update, and export\nkeeps a disabled interface disabled.\n\nPlan and apply now refuse enabled: false on the interface whose live static\naddress is the one the run connects through, which would cut the connection.\n\nTest fixtures that model an enabled interface now carry the enable element a\nreal config.xml node has.\n\nAddresses #2042\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T12:58:19Z",
          "tree_id": "4448aad33e473750cdba77528ee7dfdf17e56009",
          "url": "https://github.com/endavis/infrafoundry/commit/336321b2418c965122eb517b326c21e87c0634d4"
        },
        "date": 1797857954933,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 41.72593445441052,
            "unit": "iter/sec",
            "range": "stddev: 0.0038235497409431158",
            "extra": "mean: 23.96591024444506 msec\nrounds: 45"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6252.211268290701,
            "unit": "iter/sec",
            "range": "stddev: 0.000014401589830225704",
            "extra": "mean: 159.94341155291625 usec\nrounds: 6665"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "b57325c60a6a88e06d1c7ca2f3879f119301293e",
          "message": "fix: compare the categories of opnsense firewall rules (merges PR #2064, addresses #2043)\n\nfix: compare the categories of opnsense firewall rules and report cloned tags\n\nThe categories of a firewall rule were written but never compared, so changing\nonly categories in YAML planned nothing. They are now compared with the live\nvalue reduced to a set of UUIDs (the live value may be a comma-separated\nstring, a list or an options dict, with UUIDs or names), without the\ninfrafoundry marker category and regardless of order. The category list is read\nwithout creating anything. A rule that declares no categories means none, like\nevery other omitted field, so a category set by hand on a managed rule is\nreported and removed on the next apply. When the category list cannot be read,\ncategories are not compared.\n\nTwo live rules with one identity tag (a rule cloned in the web interface) hid\nall but the last. The plan now compares the first copy that matches the desired\nrule and warns naming every other copy by UUID and sequence. The clone is not\ndeleted. When the name is no longer in YAML, every copy is deleted.\n\nThe test fake of the box now answers the read-only category search.\n\nAddresses #2043\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T13:04:28Z",
          "tree_id": "fbf0f62609b185f9d62363c291f13e7c3202c43a",
          "url": "https://github.com/endavis/infrafoundry/commit/b57325c60a6a88e06d1c7ca2f3879f119301293e"
        },
        "date": 1797858322493,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 61.69069724633679,
            "unit": "iter/sec",
            "range": "stddev: 0.0004542826509230107",
            "extra": "mean: 16.20989946031742 msec\nrounds: 63"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9684.184101195167,
            "unit": "iter/sec",
            "range": "stddev: 0.000008167187761932143",
            "extra": "mean: 103.26115133195223 usec\nrounds: 10586"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "7f6ff7a80372fdcabd5baa336540fffc495b344c",
          "message": "fix: record and clean up each resource by its own outcome in infra destroy (merges PR #2065, addresses #2034)\n\n* fix: record and clean up each resource by its own outcome in infra destroy\n\nDestroyOrchestrator recorded all or nothing. After a success it marked every\nresource of a provider deleted whatever the runner reported. After a failure\nit marked every resource failed, including those that were deleted, and the\nexception skipped the on_destroy handlers, after_destroy hooks, known_hosts\nand tailnet removal and group handler events of the deleted ones, in this\nprovider and in the providers destroyed before it. A second destroy finds\nthose resources gone, so the work was never done.\n\nEach provider is now settled resource by resource. A resource is deleted when\na runner reported a delete outcome for its primary object and no verifier\nfinds any of its objects in state, so a half-deleted resource of several\nTerraform objects is not deleted. Runners without per-resource outcomes\ncount all resources as deleted after a success and as failed after a\nfailure. A success whose outcomes do not cover a resource records it gone,\nsays so, and runs no cleanup for it. What was deleted gets its cleanup once\nper resource even when a later resource or provider fails. The command still\nfails with the original error first; a cleanup error is added as a note and\nstops no other cleanup. The environment-level after_destroy hooks and event\nstill wait for a destroy that succeeded as a whole, like after_apply.\n\nA destroy handler that cannot be built now fails before anything is\ndestroyed unless it sets continue_on_error, as apply does since #2035\n(check_resource_handlers gains destroy=, raise_on_invalid_handlers gains\nevent_types=, both optional).\n\nA failed OPNsense destroy leaves the HA sync owed in the reload ledger of\n#2033, so the next apply or destroy runs it.\n\nAddresses #2034\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n* fix: clean up earlier providers when a later destroy cannot start\n\nWhen a provider failed before its own destroy began, for example while its\nfiles were generated or in a before_destroy hook, the resources already\ndeleted in earlier providers lost their known_hosts, tailnet and group\nhandler cleanup. That preparation is now a step of its own whose failure is\nhandled like a failed destroy.\n\nA cleanup error, such as an on_destroy handler that aborts, stops the run\nbefore the next provider is destroyed, as it did before.\n\nBREAKING CHANGE: `infra destroy` now stops before anything is destroyed when a\ndestroy handler cannot be built, for example because its script is not set or\nits type is unknown. It used to skip that handler. Fix the handler, or set\n`continue_on_error: true` on it to keep skipping it.\n\nAddresses #2034\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T13:13:59Z",
          "tree_id": "b7604e0aaf29cf8b0826e1772ae071f8ab4ce3b0",
          "url": "https://github.com/endavis/infrafoundry/commit/7f6ff7a80372fdcabd5baa336540fffc495b344c"
        },
        "date": 1797858896455,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 55.41911001209901,
            "unit": "iter/sec",
            "range": "stddev: 0.0002257045596770155",
            "extra": "mean: 18.044317199999814 msec\nrounds: 55"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 8590.430277294017,
            "unit": "iter/sec",
            "range": "stddev: 0.000005500915910516728",
            "extra": "mean: 116.40860442615684 usec\nrounds: 8992"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "3dbacb2ebef75a0971a658f526d62f385a989f7d",
          "message": "fix: refuse opnsense rule and cron job names the identity tag cannot carry (merges PR #2066, addresses #2044)\n\nFirewall rules, NAT rules and cron jobs carry their resource name in the\ndescription as [infrafoundry:<name>], and the tag is read back with a pattern\nthat allows only [a-z0-9-]. The validators did not check the name, so a name\nsuch as Allow_DNS was written and every later read rejected the tag as\nmalformed.\n\nOffline validation now reports such a name as an error that names the allowed\npattern, for all three types, before anything is written. encode_identity also\nrefuses a name it could not read back, as a last guard.\n\nA tag that is already malformed on a box still stops every plan and apply that\nreads it, until the description is repaired in the web interface; that is\nunchanged.\n\nOne existing test used a name with an underscore; it now uses a valid one.\n\nAddresses #2044\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T13:21:06Z",
          "tree_id": "f5f03b7c3322676cbbeb12928a6ade93ede7d13b",
          "url": "https://github.com/endavis/infrafoundry/commit/3dbacb2ebef75a0971a658f526d62f385a989f7d"
        },
        "date": 1797859320279,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 56.88320871443844,
            "unit": "iter/sec",
            "range": "stddev: 0.0009055955739876222",
            "extra": "mean: 17.57988029508212 msec\nrounds: 61"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 8998.73392269779,
            "unit": "iter/sec",
            "range": "stddev: 0.000018006890447288536",
            "extra": "mean: 111.12674389423478 usec\nrounds: 10359"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "cc2620d6a5d4ed062cd72907e44ac7640d7839e0",
          "message": "fix: clear kea subnet fields that were removed from yaml (merges PR #2067, addresses #2048)\n\nA kea subnet field left out of YAML was compared as empty but not sent, and a\nwrite to an existing subnet changes only the fields it sends. When the firewall\nstill held a value, for example after pools or a DNS option were removed, every\nplan showed the same update and the update never removed the value.\n\nEach field now has one rule, for DHCPv4 and DHCPv6, documented in the Kea\nsection of the OPNsense provider guide:\n\n- pools, valid_lifetime and description are cleared: an update sends an empty\n  value for them. DHCPv6 dns_servers and dns_search_list are cleared too.\n- The DHCPv4 option_data entries stay unmanaged, as before, because OPNsense\n  auto-collect fills them; they are cleared only when the entry sets\n  auto_collect: false, so a subnet that relies on auto-collect is not touched.\n- match_client_id, auto_collect and interface are unmanaged when left out. A\n  flag has no removed state and an interface cannot be cleared; before, a live\n  flag set to 0 or 1 showed as a difference on every plan.\n\nA new subnet is added without the empty values. The first plan after upgrading\nshows an update for a subnet whose live pools, lifetime or description are no\nlonger in YAML.\n\nAddresses #2048\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T13:27:18Z",
          "tree_id": "835c5a3539878ba92d8e2a10034224e4de692a8e",
          "url": "https://github.com/endavis/infrafoundry/commit/cc2620d6a5d4ed062cd72907e44ac7640d7839e0"
        },
        "date": 1797859686141,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 92.44288324723036,
            "unit": "iter/sec",
            "range": "stddev: 0.0008294175683637531",
            "extra": "mean: 10.817490377551163 msec\nrounds: 98"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13386.84348529418,
            "unit": "iter/sec",
            "range": "stddev: 0.000005137949194803749",
            "extra": "mean: 74.70020853672696 usec\nrounds: 14338"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "221127162d6bc40bcf262601b6c385f7179f9c3d",
          "message": "fix: resolve secrets in lifecycle hooks as documented (merges PR #2068, addresses #2047)\n\nA hook's env value \"{{ secrets.a.b }}\" was looked up as key b in a file\na.yaml of the secrets directory. When that failed it logged a warning\nand gave the hook an empty string. The docs, and the event handlers,\ntreat a.b as a dotted path into the environment's secrets.yaml and fail\nwhen it is missing.\n\nHookManager now takes an env_config_loader (the orchestrator passes\nConfigManager.load_environment) and resolves the templates through the\nsame SecretRefLookup the event handlers use. A path that resolves\nnowhere, or an environment that cannot be loaded, fails the hook before\nthe script starts. The error names the env key and the template, never a\nvalue, and no value is logged. A failed hook is handled as before:\ncontinue_on_error decides whether the operation stops.\n\nThe old <file>.yaml lookup stays as a fallback when secrets.yaml has no\nsuch path. secrets.yaml wins, and the fallback logs a deprecation\nwarning naming the reference.\n\nBREAKING CHANGE: a hook whose \"{{ secrets.a.b }}\" does not resolve now\nfails instead of running with an empty value. Migration: put the value\nat a.b in the environment's secrets.yaml (the legacy a.yaml file still\nworks with a deprecation warning), or remove the template from the\nhook's env.\n\nAddresses #2047\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T13:33:29Z",
          "tree_id": "f9fe7e4d71eafcd64a9abf41ec3876419d77b51a",
          "url": "https://github.com/endavis/infrafoundry/commit/221127162d6bc40bcf262601b6c385f7179f9c3d"
        },
        "date": 1797860064818,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 60.95979384024587,
            "unit": "iter/sec",
            "range": "stddev: 0.000529805294665273",
            "extra": "mean: 16.404254952381358 msec\nrounds: 63"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9791.74721138337,
            "unit": "iter/sec",
            "range": "stddev: 0.000006438596585061634",
            "extra": "mean: 102.12681949524317 usec\nrounds: 10659"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "dee9b24e704b4f7d9effbc9344064f1d7f62c427",
          "message": "fix: remove tailnet devices just before their provider is applied (merges PR #2069, addresses #2053)\n\nfix: remove tailnet devices just before their provider applies, and only the offline or sole online one\n\nWhen an apply replaces or deletes an instance with a tailscale block, the old\ntailnet device used to be removed before any provider started, so a failure\nof an earlier provider left the old instance running without its tailnet\naccess. The removal now runs immediately before the provider that owns the\ninstance is applied, in serial and in parallel applies, through a new\noptional before_provider callback of the deployment executor.\n\nThe removal also deleted every device with the same hostname and a shared\ntag, online or not. It now deletes every offline match, and an online match\nonly when it is the only online one. With several online matches none of\nthose is deleted; the run warns and lists them by name and id. A match whose\nonline state cannot be read counts as online. A destroy uses the same\nnarrowing.\n\nIf the replacement itself fails after the removal the old instance can still\nbe off the tailnet, and the only online match is removed even when it belongs\nto another environment; docs/providers/tailscale.md says both.\n\nAddresses #2053\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T13:41:34Z",
          "tree_id": "b711af71a6fe3886ba1327cde598a36eacbf1787",
          "url": "https://github.com/endavis/infrafoundry/commit/dee9b24e704b4f7d9effbc9344064f1d7f62c427"
        },
        "date": 1797860550837,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 83.90677133194278,
            "unit": "iter/sec",
            "range": "stddev: 0.00006528514743025954",
            "extra": "mean: 11.917989265060738 msec\nrounds: 83"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13003.302065715725,
            "unit": "iter/sec",
            "range": "stddev: 0.000004979485563401671",
            "extra": "mean: 76.90354303439449 usec\nrounds: 13861"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "6441c5c90e1ca22dfd6f0649ccf4e92b746fe6a0",
          "message": "fix: escape values in the kubernetes terraform templates (merges PR #2070, addresses #2045)\n\nThe Kubernetes templates wrote YAML values into Terraform strings and\nheredocs as they were. A quote, backslash or newline in a label,\nannotation, name or env value made the file invalid. A \"${...}\" or\n\"%{...}\" in a value (common in shell scripts held in a ConfigMap) was\nevaluated by Terraform, and a ConfigMap value with a line \"EOT\" ended\nits heredoc.\n\nEvery quoted value in the templates now goes through the hcl_string\nfilter, and the heredocs (ConfigMap data, Helm values, manifest spec)\nbecame string literals. The filter moved to infrafoundry.core.hcl; the\nold infrafoundry.providers.tailscale.hcl import keeps working. The\nfilter now writes non-ASCII text as written and escapes control\ncharacters with sequences HCL accepts: JSON's surrogate pairs and \\b and\n\\f are not valid HCL, so an emoji or a form feed failed before.\n\nPlain values render as before. A ConfigMap value keeps the one trailing\nnewline the heredoc added, so existing ConfigMaps do not change. Secret\n\"var.\" references and depends_on entries are still written as\nreferences. A value whose every line is indented was stripped of that\nindent by the old \"<<-\" heredoc; it is now kept as written.\n\nBREAKING CHANGE: \"${...}\" in a Kubernetes YAML value is now passed to\nthe cluster literally instead of being evaluated by Terraform, so a\n\"$${...}\" written to work around it is now sent as \"$${...}\". Migration:\nwrite the value as it should reach the cluster. No such workaround\nexists in the repository's docs, examples or blueprints.\n\nAddresses #2045\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T13:48:02Z",
          "tree_id": "61b0cb0b3cf780d93cfd129784ec9fae72c3fcdb",
          "url": "https://github.com/endavis/infrafoundry/commit/6441c5c90e1ca22dfd6f0649ccf4e92b746fe6a0"
        },
        "date": 1797860947856,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 44.11708538777317,
            "unit": "iter/sec",
            "range": "stddev: 0.0007890594238131764",
            "extra": "mean: 22.666955244444708 msec\nrounds: 45"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6200.049576884444,
            "unit": "iter/sec",
            "range": "stddev: 0.000011037211321630931",
            "extra": "mean: 161.2890328697186 usec\nrounds: 6541"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "529308bba9b5ddb769115f65bae105167826917d",
          "message": "fix: let infra apply and destroy enforce error-level policies (merges PR #2071, addresses #2041)\n\n* fix: let infra apply and destroy enforce error-level policies\n\nPolicies with level error blocked only infra plan --enforce-policies. The\napply and destroy commands had no such option, so nothing stopped an apply\nthat broke an error-level policy. infra apply and infra destroy now accept\n--enforce-policies with the meaning it has for plan. The default is\nunchanged: without the flag, violations are not checked.\n\nFor apply the check runs in the plan step that starts every apply, so it\ncomes before the before_apply hooks, handlers and any device change. For\ndestroy it checks the resources the destroy is scoped to, before the\nBEFORE_DESTROY event, hooks, the confirmation prompt and any deletion. The\nnew parameters of Orchestrator.apply and Orchestrator.destroy are optional.\n\nThe failed-check message no longer names --skip-policies, an option that\ndoes not exist; it points at running without --enforce-policies.\n\nAddresses #2041\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n* fix: refuse to enforce policies that were not fully loaded\n\nWith --enforce-policies, a policy file that failed to load (invalid YAML or\nstructure) was skipped with a warning, and a run with no loaded policies\nskipped the check entirely, so the run reported nothing wrong. A policy type\nwithout an evaluator was skipped the same way.\n\nPolicyEngine now records the files it could not load in load_errors and\nlists applicable policies without an evaluator through\nunevaluable_policies(). PolicyChecker.ensure_enforceable() is the one place\nthat acts on them: when enforcing, plan, apply and destroy raise a\nPolicyError naming the files or policies before any hook, prompt or\ndeletion. Enforcing with no policies at all is not an error; it prints a\nwarning naming the directory that was searched. The plan workflow now runs\nthe check whenever it enforces, and an enforcing destroy raises when no\npolicy check is wired in instead of returning.\n\nWithout --enforce-policies nothing changes, including the logged warnings.\n\nBREAKING CHANGE: infra plan --enforce-policies now fails when a policy file\ncannot be loaded or a policy type has no evaluator (allowed_regions has\nnone), where it used to skip them and pass. Fix or remove the broken file or\npolicy, or run without --enforce-policies.\n\nAddresses #2041\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n* fix: count ignored policy files as not loaded\n\nA policy file without a \"policies\" list, or named *.yml, was ignored without\na record, so an enforcing run passed as if the policies did not exist. Such\nfiles are now recorded as load errors. An empty file is still fine.\n\nThe evaluation and the list of applicable policies treated an empty\nenvironments list differently. Both now use the same rule: a policy without\nenvironments, or with an empty list, applies everywhere. One environment name\nmay also be written without a list; it used to match parts of the name.\n\nAddresses #2041\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T13:55:16Z",
          "tree_id": "ac5707bb14e1b75b5b494716a1432e9ed7a43587",
          "url": "https://github.com/endavis/infrafoundry/commit/529308bba9b5ddb769115f65bae105167826917d"
        },
        "date": 1797861380097,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 83.67915562423097,
            "unit": "iter/sec",
            "range": "stddev: 0.00011102129863072085",
            "extra": "mean: 11.950407392858898 msec\nrounds: 84"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13172.165157923488,
            "unit": "iter/sec",
            "range": "stddev: 0.00000493646818005001",
            "extra": "mean: 75.91766334621664 usec\nrounds: 14255"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "4555ffcbb85a07cf19868bb2963683d423b88091",
          "message": "fix: select the esxi ovf vm by its exact name (merges PR #2072, addresses #2036)\n\nThe OVF deployment found its VM with a substring grep over the inventory, so\nthe lookup for \"web\" also matched \"web-2\". It did so when it set MAC\naddresses, powered the VM on, and powered it off and destroyed it.\n\nA small script on the host now collects the candidates from the inventory and\ncompares the name in each VM's own summary record with the configured name as\nplain text. It acts only when exactly one VM matches. With no match, or more\nthan one, the provisioner fails and touches no VM. Names with spaces, quotes,\nbrackets and regex characters work, and the name is escaped in the generated\nTerraform.\n\nThe MAC addresses are set in the same script. A failed step now fails the\ndeployment instead of being ignored.\n\nAddresses #2036\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T14:01:04Z",
          "tree_id": "60867b13497671b169d195cfa53d739996e4b4d9",
          "url": "https://github.com/endavis/infrafoundry/commit/4555ffcbb85a07cf19868bb2963683d423b88091"
        },
        "date": 1797861722342,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 46.10727553874033,
            "unit": "iter/sec",
            "range": "stddev: 0.0002366244635466934",
            "extra": "mean: 21.68855106521699 msec\nrounds: 46"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6223.232672137871,
            "unit": "iter/sec",
            "range": "stddev: 0.000012073808471987763",
            "extra": "mean: 160.6881909585536 usec\nrounds: 6614"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "8c8f1462b6ac8549b8f7fd14320467bbd1747235",
          "message": "fix: check the new corosync.conf before it replaces the old one (merges PR #2073, addresses #2037)\n\nThe remote script wrote the new file from its input and moved it over\ncorosync.conf at once. When the SSH connection ended early, the input ended\nearly too, and the partial file became the configuration of the whole cluster.\n\nThe script now compares the checksum of what arrived with the checksum of the\ntext that was sent. When they differ it removes the new file, leaves\ncorosync.conf alone and exits with its own code, which the apply reports as\n\"did not arrive intact\".\n\nBREAKING CHANGE: `build_remote_script` in the Proxmox corosync manager takes a\nsecond required argument, the sha256 of the new content. Callers outside this\nrepository must pass it.\n\nAddresses #2037\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T14:07:12Z",
          "tree_id": "00cf91b677e4f03f992da2d688829eda1ee1013d",
          "url": "https://github.com/endavis/infrafoundry/commit/8c8f1462b6ac8549b8f7fd14320467bbd1747235"
        },
        "date": 1797862102273,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 59.199689078791344,
            "unit": "iter/sec",
            "range": "stddev: 0.0014485623816790172",
            "extra": "mean: 16.891980609375466 msec\nrounds: 64"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9831.309966687057,
            "unit": "iter/sec",
            "range": "stddev: 0.000005822671497038193",
            "extra": "mean: 101.71584492691758 usec\nrounds: 10595"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "df8be60de021b121f0b93bc9516f4d5474d6e683",
          "message": "docs: correct the pages the code audit found out of date (merges PR #2074, addresses #2052)\n\nRemove the scored design principles assessment of December 2025. It described\ncode that has changed since, and nothing keeps it current. The runner guide\nlinked to it as a protocols reference; it now links to ADR-0010.\n\nSeveral pages said that infra plan is offline. Only its validation is: the\nrunners then read live state, and Terraform gets the secrets it needs, from a\nvault if that is where they are. The pages now say so.\n\nThe infra rollback examples were checked and already use the right syntax.\n\nAddresses #2052\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T14:14:34Z",
          "tree_id": "ead913b80e89dbf6f819ea78e613c9f94ec80eb1",
          "url": "https://github.com/endavis/infrafoundry/commit/df8be60de021b121f0b93bc9516f4d5474d6e683"
        },
        "date": 1797862531355,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 45.780136636258455,
            "unit": "iter/sec",
            "range": "stddev: 0.0004538970554171282",
            "extra": "mean: 21.84353463043156 msec\nrounds: 46"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6211.978779493207,
            "unit": "iter/sec",
            "range": "stddev: 0.000010436927631552074",
            "extra": "mean: 160.9793007183426 usec\nrounds: 6541"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "a30ede463ac6ec5ab089b18b214802a8a2d23d73",
          "message": "fix: include lag members in the qnap lock-out check without protected_ports (merges PR #2075, addresses #2040)\n\nWithout protected_ports, the lock-out check guarded the members of the\nmanagement VLAN against VLAN changes but not against LACP changes. Shrinking or\ndeleting a LAG that carries the management VLAN, or moving one of its member\nports into a LACP group, was accepted.\n\nThese changes are now refused, unless allow_lockout_risk is set. The message\nsays that protected_ports can name the ports that matter. When protected_ports\nis set, nothing changes.\n\nTwo tests that change LACP groups on management VLAN ports now set\nprotected_ports, because they test something else.\n\nAddresses #2040\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T14:20:15Z",
          "tree_id": "a154fae07241351c35e2817e4c765fbb7d62c26d",
          "url": "https://github.com/endavis/infrafoundry/commit/a30ede463ac6ec5ab089b18b214802a8a2d23d73"
        },
        "date": 1797862886654,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 63.509089635373265,
            "unit": "iter/sec",
            "range": "stddev: 0.0012033093313204909",
            "extra": "mean: 15.74577758461555 msec\nrounds: 65"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10486.941308284493,
            "unit": "iter/sec",
            "range": "stddev: 0.000008980455537620289",
            "extra": "mean: 95.35668891462358 usec\nrounds: 11222"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "3984533bdbc74e9dac314fa5bdea5630840e663b",
          "message": "refactor: load an environment once per run (merges PR #2076, addresses #2050)\n\nSettings loaders and services build a new ConfigManager per call, so\none plan parsed the same YAML and decrypted the same secrets once per\ncomponent. load_environment now shares its result between managers in\nthe process. An entry is keyed by config dir, environment and the SOPS_,\nAGE and INFRAFOUNDRY_ environment variables, and is reused only while\nthe name, mtime and size of the files in the base and environment\ndirectories are unchanged, so edits and new files are seen by the next\nmanager. A manager with a custom secret provider never shares. Callers\nget deep copies. Entries stay in memory only. Tests reset the shared\ncache in an autouse fixture.\n\nAddresses #2050\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T14:27:47Z",
          "tree_id": "a172807ea36660d7d80d24e10c7576dfa0be08cf",
          "url": "https://github.com/endavis/infrafoundry/commit/3984533bdbc74e9dac314fa5bdea5630840e663b"
        },
        "date": 1797863336453,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 83.73459616375364,
            "unit": "iter/sec",
            "range": "stddev: 0.00006296140940594842",
            "extra": "mean: 11.942495047618943 msec\nrounds: 84"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12995.575961948905,
            "unit": "iter/sec",
            "range": "stddev: 0.000004715785572851634",
            "extra": "mean: 76.94926357461983 usec\nrounds: 14015"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "d60f133828a91727f741c3e230a2160d65026bb9",
          "message": "fix: keep the environment lock with one run at a time (merges PR #2077, addresses #2046)\n\nTwo runs could hold the same environment lock, and a run could delete the\nlock of another.\n\nLockRepository.acquire took over an expired lock by reading the row and\nupdating it unconditionally, so two runs that read the same expired row\nboth succeeded. The takeover is now one conditional UPDATE that repeats the\nvalues it read and checks the row count (compare-and-swap); the loser looks\nat the winner's row and ends as \"locked\". An insert race already ended as\n\"locked\" and still does. It uses plain SQL, so it behaves the same on\nSQLite and PostgreSQL, and needs no schema change.\n\nenvironment_lock released with force=True, so a run whose lock had expired\nand been taken over deleted the new holder's row. The release now deletes\nonly the row the run acquired (locked_by plus the acquired_at that acquire\nreturned), the heartbeat extends only that row, and a taken-over lock is\nleft alone with a warning. A row that is already gone (infra unlock\n--force, state prune) is not an error. infra unlock --force still deletes\nany row.\n\nCommands that change an environment's state or infrastructure but did not\ntake the lock now do: infra reset, infra move-package (both environments,\nin name order, not with --dry-run), state prune, state rename-env and state\nreconcile (around the write). The list of locking commands, with the reason\nfor each command that does not lock, is in ADR-0002 and the user docs.\ninfra reset and infra move-package gain --lock-timeout (default 0, fail\nfast). state rename-env leaves its own lock row under the old name instead\nof renaming it.\n\nAddresses #2046\n\nBREAKING CHANGE: infra reset, infra move-package, state prune, state\nrename-env and state reconcile now fail when the environment lock is held by\nanother run, as apply does; release it with infra unlock or wait with\n--lock-timeout (reset, move-package). LockRepository.release and extend,\nand StateManager.release_lock, extend_lock and rename_environment, gain\noptional parameters; callers that pass none behave as before.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T14:34:35Z",
          "tree_id": "7c85021a5bfe44d25076ec70eb3739bda43e726d",
          "url": "https://github.com/endavis/infrafoundry/commit/d60f133828a91727f741c3e230a2160d65026bb9"
        },
        "date": 1797863727607,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 63.83147475742987,
            "unit": "iter/sec",
            "range": "stddev: 0.0001990367861828276",
            "extra": "mean: 15.666252484376475 msec\nrounds: 64"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9971.30875215048,
            "unit": "iter/sec",
            "range": "stddev: 0.000014661656635337994",
            "extra": "mean: 100.28773803482248 usec\nrounds: 10677"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "6276284cfc7fc967a99acbfb0a5235a6fc55fb5b",
          "message": "feat: add state prune-history to limit the history kept in the state database (merges PR #2078, addresses #2049)\n\nThe state database only grows: resource rows, deployments, events, audit\nentries and health results are appended and never removed, so every query\nslows down with each apply and scheduled health check. `state prune` only\nremoves a whole environment or provider.\n\n`foundry state prune-history --keep-days <n> [--env <name>] [--dry-run]`\ndeletes old rows that nothing reads, in one transaction and in batches of\nids, after a backup that must succeed. It always keeps the newest row of\neach resource and what the managed set, reconcile and `infra deployed`\nread, deployments that hold a lock, run or back one of the newest rollback\npoints, the newest on_create and reload ledger rows, and the newest health\nresult per target. The audit trail is kept unless `--include-audit` is\ngiven; its entries have per-entry checksums, so removing old ones keeps\n`state audit verify` valid. It holds the lock of\nevery affected environment while it backs up and deletes, and refuses while\nanother run holds one. `--vacuum` shrinks a SQLite file afterwards. `infra rollback to` of\na pruned id now says so.\n\nAddresses #2049\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T14:41:43Z",
          "tree_id": "4ec5a60e2bf72d6159c1e2da5e31f06b3a75a957",
          "url": "https://github.com/endavis/infrafoundry/commit/6276284cfc7fc967a99acbfb0a5235a6fc55fb5b"
        },
        "date": 1797864176737,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 44.748849854619,
            "unit": "iter/sec",
            "range": "stddev: 0.0002644878836486416",
            "extra": "mean: 22.34694306666698 msec\nrounds: 45"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6209.808713716361,
            "unit": "iter/sec",
            "range": "stddev: 0.000009886209880502002",
            "extra": "mean: 161.03555618245989 usec\nrounds: 6559"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "0671d547a275a44097588da15c1cf6d3d903430e",
          "message": "test: tighten the suite with spec'd client mocks and a clean environment (merges PR #2079, addresses #2051)\n\ntest: tighten the suite with spec'd client mocks, real assertions and a clean environment\n\nDevice and API client mocks were bare MagicMock(), so a call to a method\nthe client does not have, or a misspelled one, passed. Shared factories in\ntests/helpers/mocks.py now build them with create_autospec: OPNsenseClient,\nSystemClient, ProxmoxClient, OCIClient, requests.Session and Orchestrator\n(with a spec'd config_manager). They replace the bare mocks in the OPNsense\n(about 330 sites), Proxmox, OCI, Tailscale, QNAP, MikroTik and OpenWRT CLI,\nAIQUM setup and migrate tests. The specs found no call to a missing method\nin the source. tests/test_spec_mocks.py pins that a misspelled method or a\nwrong signature fails.\n\nTests that could not fail now check something: a malformed YAML file must\nraise, a failed apply must raise, a recorded dependency is read back, a\nmissing OCI credential must stop before a client is built, an empty\nBitwarden value is read back, and a frozen dataclass raises\nFrozenInstanceError instead of any Exception.\n\ntests/conftest.py clears the InfraFoundry, SOPS, AWS, Bitwarden, restic,\nKUBECONFIG and per-provider credential variables before every test, so the\nresult no longer depends on the developer's shell. Tests marked\nintegration keep their environment, since the live tests are enabled by\nsuch variables. tests/test_hermetic_suite.py checks the list covers every\nvariable src reads. The shared environment cache tests relied on\nSOPS_AGE_KEY_FILE from the shell; they now set a placeholder key file.\n\nAddresses #2051\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T14:56:28Z",
          "tree_id": "22cc0cdca6691db674a95c51354ef9ff756a6eb9",
          "url": "https://github.com/endavis/infrafoundry/commit/0671d547a275a44097588da15c1cf6d3d903430e"
        },
        "date": 1797865041380,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 87.19328781248078,
            "unit": "iter/sec",
            "range": "stddev: 0.0017123875760617165",
            "extra": "mean: 11.468772712764489 msec\nrounds: 94"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12345.106291779482,
            "unit": "iter/sec",
            "range": "stddev: 0.00001114952291724587",
            "extra": "mean: 81.00375779396026 usec\nrounds: 13472"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "cdc78a9404d7146c74297e18b8fbcb41570aa1d0",
          "message": "refactor: align ci.yml's python matrix and ci-complete gate with the template (merges PR #2081, addresses #2015)\n\nPort the template's versions-array matrix script (Linux-only per ADR-0001),\nthe full_matrix and all_os inputs, and a ci-complete that requires test, lint\nand docs to succeed. An empty matrix is now a setup error.\n\nAdopt tests/test_workflow_scripts.py and tests/test_workflow_gates.py. The four\nmatrix tests expect Linux-only entries, and the griffe lock-file test is a\nstrict xfail until the local stopgap goes (pyproject-template#1513). Both are\nrecorded in the divergences doc.\n\nAddresses #2015\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T16:34:48Z",
          "tree_id": "cbf16ec02aa9890f946f52a80c5de97b9e1256be",
          "url": "https://github.com/endavis/infrafoundry/commit/cdc78a9404d7146c74297e18b8fbcb41570aa1d0"
        },
        "date": 1797870940398,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 62.52303123933865,
            "unit": "iter/sec",
            "range": "stddev: 0.0003824794101492478",
            "extra": "mean: 15.994106174602958 msec\nrounds: 63"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9846.352866947758,
            "unit": "iter/sec",
            "range": "stddev: 0.000006929778845484591",
            "extra": "mean: 101.56044715366646 usec\nrounds: 10663"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "3d782fe04b008d0adacee0442fbf222b944e4bdd",
          "message": "feat: show which opnsense resources and fields a plan changes (merges PR #2082, addresses #2080)\n\nBelow each OPNsense count line, infra plan now lists every resource it\nadds, updates or deletes, and an update lists the changed fields with old\nand new values. Values are shown only for fields on a per-type allow-list\n(SAFE_FIELDS); anything else, including text that assigns a credential\nkeyword, prints \"(changed)\". Names and device text are stripped of control\ncharacters and never read as Rich markup. Lists are capped per action;\n--verbose lifts the caps. Counts, the changes summary and the drift output\nare unchanged.\n\nA DHCPv4 subnet update that would clear the live routers value now warns\nat plan time, naming both remedies, and infra doctor warns offline for an\nentry with auto_collect: false and no routers.\n\ninfra apply now plans first, prints the plan, then asks for confirmation.\nThe question is always asked once the plan step has finished without an\nerror, also when nothing was planned; the output then says so. The\nenvironment lock is held through the prompt, and a refusal, Ctrl-C or EOF\nreleases it and applies nothing, with no hook or handler run. The apply is\nnot a replay of the shown plan: the plan step runs once, but Terraform and\nthe OPNsense managers compare with the live state again.\n\nBREAKING CHANGE: infra apply asks \"Do you want to continue?\" after the\nplan is generated and shown instead of before it; --auto-approve still\nasks nothing.\n\nAddresses #2080\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T16:40:40Z",
          "tree_id": "5214df136fefa9f082a519521e7e840d59d367c1",
          "url": "https://github.com/endavis/infrafoundry/commit/3d782fe04b008d0adacee0442fbf222b944e4bdd"
        },
        "date": 1797871310092,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 56.70234940872581,
            "unit": "iter/sec",
            "range": "stddev: 0.0001217443211737274",
            "extra": "mean: 17.635953543859898 msec\nrounds: 57"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 8649.909832769426,
            "unit": "iter/sec",
            "range": "stddev: 0.00000614082236831841",
            "extra": "mean: 115.60814151051466 usec\nrounds: 9017"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "cbae9cdc5f29a5c71cbb4066eb6e61738d1efcd2",
          "message": "chore: require ci-complete in the managed repository settings (merges PR #2085, addresses #2084)\n\nThe live `main` ruleset now requires `ci-complete` next to `require-label`.\nRecord it in `.github/repo-settings.toml`, so `doit repo_settings_sync` does\nnot remove it again, and add a test that keeps both checks and verifies that\neach one is an existing job.\n\nCorrect the documented bypass mode, and list the settings file as a template\ndivergence.\n\nAddresses #2084\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T16:50:29Z",
          "tree_id": "6e49eac813211740f51c0bc41536763b0e90f423",
          "url": "https://github.com/endavis/infrafoundry/commit/cbae9cdc5f29a5c71cbb4066eb6e61738d1efcd2"
        },
        "date": 1797871905968,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 83.5823628374593,
            "unit": "iter/sec",
            "range": "stddev: 0.00010724612382119722",
            "extra": "mean: 11.964246595237764 msec\nrounds: 84"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13190.767010757845,
            "unit": "iter/sec",
            "range": "stddev: 0.000005519003787936266",
            "extra": "mean: 75.81060291523922 usec\nrounds: 14201"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "9347b00ebc17640e7233498575fb03e1df37cf71",
          "message": "docs: remove fixed gaps from the drift and opnsense coverage docs (merges PR #2087, addresses #2086)\n\nThe drift guide still listed three comparison gaps that are fixed (#2042,\n#2043, #2048). Replace them with what is still not compared.\n\nThe coverage page and ADR-0014 called the opnsense firmware update not yet\nverified live; the closing comment of #1452 records the live runs.\n\nUse generic interface wording in ADR-0013 and ADR-0014.\n\nAddresses #2086\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T17:05:30Z",
          "tree_id": "1a55345eeee7e2ece998120d2721e2d8a8484337",
          "url": "https://github.com/endavis/infrafoundry/commit/9347b00ebc17640e7233498575fb03e1df37cf71"
        },
        "date": 1797872800544,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 45.696869087756426,
            "unit": "iter/sec",
            "range": "stddev: 0.0001758023035525459",
            "extra": "mean: 21.883337304347844 msec\nrounds: 46"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6235.472834625736,
            "unit": "iter/sec",
            "range": "stddev: 0.000010474978304264913",
            "extra": "mean: 160.37276186129384 usec\nrounds: 6576"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "ed293e3b01b7ef611fa731a3f30bebee90ad7e0c",
          "message": "refactor: store less resource configuration in the state database (merges PR #2089, addresses #2088)\n\n* refactor: store less resource configuration in the state database\n\nEvery plan, apply and destroy stored the full rendered configuration of each\nresource, and every apply stored it again in the deployment's snapshot.\n\nThe snapshot now lists provider, type and name only; infra rollback applies the\nchecked-out configuration and never read the rest. In the resource rows, a leaf\nthat holds a value from the package's secrets.yaml is stored as the marker\n<package-secret>. The fields later runs read from a row (KEPT_FIELDS) stay as\nthey are, and a guard test checks for every managed type that a marker never\nchanges the derived key. Generation and the runners still get the real values.\n\nOlder rows and snapshots can still be read. The state management page describes\nwhat is stored and how to clean rows written by earlier versions.\n\nAddresses #2088\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n* refactor: keep config as an optional field of the rollback snapshot type\n\nSnapshots written by earlier versions still hold it, so the type names it as\noptional instead of dropping it, and the public API stays compatible.\n\nAddresses #2088\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T17:36:08Z",
          "tree_id": "ac594c4d8ebb8c7d779b1ae04fafc5cec3ac4616",
          "url": "https://github.com/endavis/infrafoundry/commit/ed293e3b01b7ef611fa731a3f30bebee90ad7e0c"
        },
        "date": 1797874626624,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 55.635921257451905,
            "unit": "iter/sec",
            "range": "stddev: 0.00019912319614954962",
            "extra": "mean: 17.973999124999832 msec\nrounds: 56"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 8678.972718586961,
            "unit": "iter/sec",
            "range": "stddev: 0.00000604753043401661",
            "extra": "mean: 115.22100972369593 usec\nrounds: 9050"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "035c5a6f9873df219b4557a108fb7061d55d5bed",
          "message": "feat: warn when a short package secret is used in a plain field (merges PR #2093, addresses #2090)\n\nState rows hold a marker in place of values from a package's secrets.yaml, but\nvalues under 8 characters are matched only in fields with a secret-like name.\ninfra plan and infra doctor now warn when such a value is the whole content of\nanother field. The warning names the package, variable, resource and field,\nnever the value, and blocks nothing.\n\nThe check shares its rule with stored_config, so the two cannot disagree.\nNumbers, values under 4 characters and identity fields are not reported.\n\nAddresses #2090\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T19:31:57Z",
          "tree_id": "0328910a8b4d056e1cb06350c192382b8410801c",
          "url": "https://github.com/endavis/infrafoundry/commit/035c5a6f9873df219b4557a108fb7061d55d5bed"
        },
        "date": 1797881577389,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 50.75459169592894,
            "unit": "iter/sec",
            "range": "stddev: 0.0005416834257510708",
            "extra": "mean: 19.702650865383884 msec\nrounds: 52"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 8052.114911345337,
            "unit": "iter/sec",
            "range": "stddev: 0.000008082143908434257",
            "extra": "mean: 124.19097479483452 usec\nrounds: 8649"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "8935658bd8afe84d450ce8069f9744681434b0ff",
          "message": "refactor: verify the files and the connection of the aiqum blueprint (merges PR #2094, addresses #2091)\n\n* refactor: verify the files and the connection of the aiqum blueprint\n\nBring the blueprint in line with console-connector. The RPM and the two helper\nscripts need a SHA-256; each file is downloaded with curl -f to a temporary\nname and renamed only after its checksum matched, with one more try. The\nrepository packages come over HTTPS. A failed pre_install_check.sh stops the\ninstallation unless aiqum_continue_on_pre_install_failure is true.\n\nThe setup script trusts exactly the certificate read from the VM over the\npinned SSH connection, and does not connect without it.\n\nThe checksum variables are required: packages that use this blueprint must add\naiqum_rpm_sha256, aiqum_pre_install_check_sha256 and aiqum_install7zip_sha256.\nThe README describes how to get them.\n\nAddresses #2091\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n* test: compare parsed urls and require tls 1.2 in the aiqum tests\n\nAddresses #2091\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n---------\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T19:45:22Z",
          "tree_id": "b1856bb68c8f558e3432d27dfcb875f6766b5562",
          "url": "https://github.com/endavis/infrafoundry/commit/8935658bd8afe84d450ce8069f9744681434b0ff"
        },
        "date": 1797882396963,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 83.1480924807928,
            "unit": "iter/sec",
            "range": "stddev: 0.00010307326666324522",
            "extra": "mean: 12.026734109757239 msec\nrounds: 82"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13101.115747407377,
            "unit": "iter/sec",
            "range": "stddev: 0.000005096522476664232",
            "extra": "mean: 76.3293767706688 usec\nrounds: 14120"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "14804a7661098f5151edd34520e2f9caaa5af983",
          "message": "refactor: keep esxi connection settings out of the ovf deployment triggers (merges PR #2095, addresses #2092)\n\ntriggers_replace of an OVF deployment held the host's address, user and\npassword, so changing one of them planned a replacement of the VM. It now\nholds only what describes the deployment: vm_name, ovf_source, host and the\nMAC addresses.\n\nThe provisioners, destroy included, read the connection settings from the\nenvironment of the Terraform process. The provider passes the hostname and\nusername of every configured host there; the password already came from the\nenvironment. A missing setting stops the step with the variable's name. The\nSSH steps use sshpass -e. ovftool still takes its login in the target URL.\n\nThe first plan after this change replaces existing OVF deployments. The ESXi\npage describes how to update the state first, so the VMs are kept.\n\nAddresses #2092\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T19:52:20Z",
          "tree_id": "24962ac0762dfaa69b5ef681cd10032574fd5852",
          "url": "https://github.com/endavis/infrafoundry/commit/14804a7661098f5151edd34520e2f9caaa5af983"
        },
        "date": 1797882800119,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 45.63861170291994,
            "unit": "iter/sec",
            "range": "stddev: 0.0005025643345754822",
            "extra": "mean: 21.91127123912975 msec\nrounds: 46"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6220.804601734976,
            "unit": "iter/sec",
            "range": "stddev: 0.000011714958606556437",
            "extra": "mean: 160.75090989372998 usec\nrounds: 6681"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "19adc29617e581ce28c345074146048e2e51ac7f",
          "message": "feat: apply the approved plan, or stop when it is out of date (merges PR #2096, addresses #2083)\n\ninfra apply and infra rollback to showed a plan, asked, and then planned a\nsecond time, so a change made while the question waited could be applied\nwithout being seen. When the operator answered the question, the apply is now\nheld to what was shown:\n\n- Terraform and OpenTofu apply the saved plan file. It lives in a private\n  directory under the environment's output and is removed when the run ends.\n- Direct runners are planned again, read-only, just before their provider is\n  applied, and compared by a keyed fingerprint that covers secrets without\n  showing them.\n- An edit to the configuration files after the plan stops the run.\n\nA difference stops the run before the first write (IF-RUNNER-005). Once an\nearlier provider was applied, the new plan is shown and the question is asked\nagain. --auto-approve shows no plan and applies the current result as before.\nThe CLI reference and ADR-0023 list what is not covered.\n\nAddresses #2083\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-21T20:04:23Z",
          "tree_id": "bde44d35ae08faf02a5717b6a51a11b97ca4361e",
          "url": "https://github.com/endavis/infrafoundry/commit/19adc29617e581ce28c345074146048e2e51ac7f"
        },
        "date": 1797883532773,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 93.78418479328695,
            "unit": "iter/sec",
            "range": "stddev: 0.0005270137581498003",
            "extra": "mean: 10.662778614583424 msec\nrounds: 96"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13037.947059944407,
            "unit": "iter/sec",
            "range": "stddev: 0.000007606633322195128",
            "extra": "mean: 76.69919162904347 usec\nrounds: 14168"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "49699333+dependabot[bot]@users.noreply.github.com",
            "name": "dependabot[bot]",
            "username": "dependabot[bot]"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "0c6f7f7f305b9f547fd07bcf9c655b3fca3e41ec",
          "message": "chore(deps): Bump pymdown-extensions from 13.1.2 to 14.0 (merges PR #2020)\n\nBumps [pymdown-extensions](https://github.com/facelessuser/pymdown-extensions) from 13.1.2 to 14.0.\n- [Release notes](https://github.com/facelessuser/pymdown-extensions/releases)\n- [Commits](https://github.com/facelessuser/pymdown-extensions/compare/13.1.2...14.0)\n\n---\nupdated-dependencies:\n- dependency-name: pymdown-extensions\n  dependency-version: '14.0'\n  dependency-type: direct:production\n  update-type: version-update:semver-major\n...\n\nSigned-off-by: dependabot[bot] <support@github.com>\nCo-authored-by: dependabot[bot] <49699333+dependabot[bot]@users.noreply.github.com>",
          "timestamp": "2026-12-22T12:04:27Z",
          "tree_id": "a45c43427236716d81385c8858381a7c7c344121",
          "url": "https://github.com/endavis/infrafoundry/commit/0c6f7f7f305b9f547fd07bcf9c655b3fca3e41ec"
        },
        "date": 1797941319491,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 57.59255812604353,
            "unit": "iter/sec",
            "range": "stddev: 0.00041499472474798625",
            "extra": "mean: 17.36335444262541 msec\nrounds: 61"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9683.994953163165,
            "unit": "iter/sec",
            "range": "stddev: 0.000007802776722663346",
            "extra": "mean: 103.26316823134668 usec\nrounds: 10652"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "1738ad4a4d40f18df96ee9fcb5609b7f1cf4eeba",
          "message": "fix: resolve a relative config directory before blueprint scripts use it (merges PR #2100, addresses #2098)\n\nA relative -c/--config-dir or INFRAFOUNDRY_CONFIG_REPO reached blueprint\nscripts as a relative INFRAFOUNDRY_PACKAGE_DIR, which broke once a script\nchanged directory. The CLI now makes the config directory absolute once\n(expanding ~, no symlink resolution, absolute input unchanged), and the\nscript handler makes its config base, blueprint and package directories\nabsolute too, covering every blueprint script that uses them.\n\nAddresses #2098\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\nCo-authored-by: Claude Opus 5.6 <noreply@anthropic.com>",
          "timestamp": "2026-12-22T14:43:11Z",
          "tree_id": "ea03beae0ca4ea846d48fcd5a07f4e764cc1d5ad",
          "url": "https://github.com/endavis/infrafoundry/commit/1738ad4a4d40f18df96ee9fcb5609b7f1cf4eeba"
        },
        "date": 1797950647105,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 68.18988638990984,
            "unit": "iter/sec",
            "range": "stddev: 0.0013810487811035728",
            "extra": "mean: 14.664931310810505 msec\nrounds: 74"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 11324.724252619253,
            "unit": "iter/sec",
            "range": "stddev: 0.000007763614074063666",
            "extra": "mean: 88.3023707856475 usec\nrounds: 12487"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "3fb369d8c1b4e24e2e221f0ae66911d1653d6b8c",
          "message": "fix: let destroy continue past an aiqum data source whose deletion is stuck (merges PR #2101, addresses #2097)\n\n* fix: let destroy continue past an aiqum data source whose deletion is stuck\n\nAdd the opt-in `infra destroy --allow-aiqum-leftover`. When AIQUM cannot\nfinish deleting a data source (failed again after the retry, still\nrunning after the wait, or an HTTP error other than 401/403 with the\nsource still listed), the destroy leaves it in AIQUM, warns by name with\ncleanup steps, repeats the warning at the end, and goes on to the VMs.\nThe leftover's state row is recorded as ERROR, never DELETED. Without\nthe flag the destroy still stops with exit 1 and the error names the\nflag. Credential, config and connection errors are not covered.\n\nAddresses #2097\n\nCo-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n* fix: give the new destroy parameter a default\n\nThe API check read `allow_aiqum_leftover` as a new required parameter of\nthe `destroy` command function. It now defaults to False, like the option.\n\nAddresses #2097\n\nCo-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n---------\n\nCo-authored-by: Claude Opus 5.6 <noreply@anthropic.com>",
          "timestamp": "2026-12-22T14:56:17Z",
          "tree_id": "2e6ecb64e23ad585129b4ad67dc1e7a10784546e",
          "url": "https://github.com/endavis/infrafoundry/commit/3fb369d8c1b4e24e2e221f0ae66911d1653d6b8c"
        },
        "date": 1797951439984,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 75.76029491102474,
            "unit": "iter/sec",
            "range": "stddev: 0.0004570277303647821",
            "extra": "mean: 13.199526231707932 msec\nrounds: 82"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13156.811893318225,
            "unit": "iter/sec",
            "range": "stddev: 0.000004903233504851444",
            "extra": "mean: 76.00625501895765 usec\nrounds: 14246"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "5077be11f13c1e58b859db69025f97e556162598",
          "message": "fix: retry the deferred aiqum registration when aiqum returns a server error (merges PR #2102, addresses #2099)\n\n* fix: retry the deferred aiqum registration on a server error\n\nThe retry pass now re-sends a create that AIQUM answered with HTTP 5xx, every\n10 s for up to 300 s, after checking that no matching data source exists yet.\n4xx and connection errors still fail at once. A registration that still fails\nis repeated as a warning after \"Apply complete!\", with the command that\nretries it. The apply still exits 0.\n\nAddresses #2099\n\nCo-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n* fix: never re-send an aiqum create over a leftover or without a read-back\n\nAfter a create answered with HTTP 5xx, the retry now removes a stale data\nsource the failed create left behind (and waits until it is gone) before it\nsends the create again, and it retries a read-back that itself fails with\n5xx. A create is never re-sent without a successful read-back. The HTTP\nstatus of AiqumAPIError is now the attribute `status`.\n\nAddresses #2099\n\nCo-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n* test: cover a stuck stale removal in a retried aiqum create\n\nA create that fails on a stuck stale removal in the retry pass must not stop\nthe later creates and must not mention the destroy flag. The docs now say the\nmanager re-sends a create after a 5xx, while the service sends each add once.\n\nAddresses #2099\n\nCo-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n* style: format the aiqum service test after the rebase\n\nAddresses #2099\n\nCo-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n---------\n\nCo-authored-by: Claude Opus 5.6 <noreply@anthropic.com>",
          "timestamp": "2026-12-22T15:08:08Z",
          "tree_id": "33d8e3443aa825b4782a29b747c095cb648fe929",
          "url": "https://github.com/endavis/infrafoundry/commit/5077be11f13c1e58b859db69025f97e556162598"
        },
        "date": 1797952154826,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 64.09841279203997,
            "unit": "iter/sec",
            "range": "stddev: 0.0012985196472091282",
            "extra": "mean: 15.601010328358466 msec\nrounds: 67"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10111.929716517641,
            "unit": "iter/sec",
            "range": "stddev: 0.000019027430358570238",
            "extra": "mean: 98.8930924199878 usec\nrounds: 11372"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "44bdd878904cb5ede3a0582aa313c515b6b5adcb",
          "message": "fix: correct the subnet id of kea dhcpv4 leases after subnets shift (merges PR #2106, addresses #2105)\n\nOPNsense before 26.7.2 numbers Kea subnets by position, so deleting a\nsubnet shifts the IDs of the later ones. Their leases keep the old ID;\nKea then NAKs the renewal and, because the stale lease still holds the\nreserved address, hands the host a pool address for a lease lifetime.\n\nThe plan now lists every active lease whose subnet ID is not the ID of\nthe subnet holding its address in Kea's running config, and the apply\ncorrects it with lease4-update (or deletes a lease in no subnet) through\nKea's control socket over SSH. It runs whenever Kea DHCPv4 is in scope,\nso it also repairs leases left stale by earlier changes, and it only\nwarns when SSH is unavailable.\n\nAddresses #2105\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-24T11:58:50Z",
          "tree_id": "50ab895c8f2add736f1cc41fbe8afa4def36f2ff",
          "url": "https://github.com/endavis/infrafoundry/commit/44bdd878904cb5ede3a0582aa313c515b6b5adcb"
        },
        "date": 1798113755789,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 65.75249400181025,
            "unit": "iter/sec",
            "range": "stddev: 0.000262875569739815",
            "extra": "mean: 15.208548590909247 msec\nrounds: 66"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10365.152965310797,
            "unit": "iter/sec",
            "range": "stddev: 0.000006879489573722525",
            "extra": "mean: 96.47710972975642 usec\nrounds: 11100"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "df9e6a3a9e4e7fb2fda0e057be2a2fcd0d5ca935",
          "message": "feat: upgrade opnsense to a new major release (merges PR #2108, addresses #2107)\n\nAdd `foundry provider opnsense upgrade --env <env> --series X.Y`. It\nchecks every declared firewall read-only and refuses one that is not on\nits latest minor release, whose offered major series is not the target,\nthat needs a reboot, or that cannot take a snapshot. It asks once, then\nfor each firewall in turn (HA backup before primary) takes a boot\nenvironment snapshot, starts core/firmware/upgrade, waits for the new\nseries across reboots and runs the endpoint check. It stops at the\nfirst failure and names the snapshot to roll back to.\n\nwait_for_update is refactored onto a shared wait_for_version. The\nsnapshots/add payload and the isSupported response key are inferred\nfrom the API and checked fail-closed until a live run confirms them.\nThe registry test no longer asserts that core/firmware/upgrade is\nunregistered, since registering it is now intended.\n\nAddresses #2107\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-24T13:06:08Z",
          "tree_id": "a4862c2199a1a79218463a498872c71fb9dec0e7",
          "url": "https://github.com/endavis/infrafoundry/commit/df9e6a3a9e4e7fb2fda0e057be2a2fcd0d5ca935"
        },
        "date": 1798117633381,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 45.20519687622876,
            "unit": "iter/sec",
            "range": "stddev: 0.000535842862529192",
            "extra": "mean: 22.121350399999073 msec\nrounds: 45"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 6229.406688000016,
            "unit": "iter/sec",
            "range": "stddev: 0.000012163942990572073",
            "extra": "mean: 160.5289315796871 usec\nrounds: 6577"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "29f4d453f15327bc6b041b85251c9b2b8b92a106",
          "message": "fix: do not refuse an opnsense major upgrade because the upgrade itself reboots (merges PR #2111, addresses #2109)\n\nmajor_upgrade_refusals treated status_reboot \"1\" as a pending reboot. On\na box offered a major upgrade that flag says the upgrade will reboot, so\nevery such box was refused. Only needs_reboot now counts.\n\nThe status_reboot case of test_pending_reboot_is_refused is dropped, with\napproval, and regression tests use the reply shape a live 26.1 box sends.\nThe isSupported reply's supported key, confirmed by the same probe, is\nnow documented as verified; the snapshots/add payload stays inferred.\n\nAddresses #2109\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-24T13:37:59Z",
          "tree_id": "bd9dba750d0716c872c0b89782ea17126b513588",
          "url": "https://github.com/endavis/infrafoundry/commit/29f4d453f15327bc6b041b85251c9b2b8b92a106"
        },
        "date": 1798119550104,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 79.55540462127286,
            "unit": "iter/sec",
            "range": "stddev: 0.00139160092567901",
            "extra": "mean: 12.569856250000182 msec\nrounds: 84"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12753.256062111133,
            "unit": "iter/sec",
            "range": "stddev: 0.000008362274878257418",
            "extra": "mean: 78.41134806121528 usec\nrounds: 14055"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "e510f0afb39d9741bcb8da9df530f92b36a939ee",
          "message": "chore: bump opnsense-openapi to 0.9.0 for 26.7.8-26.7.11 specs (merges PR #2114, addresses #2112)\n\n0.8.1 bundles OPNsense API specs only up to 26.7.7, so the endpoint\ncheck is skipped on later 26.7 firewalls. 0.9.0 bundles 26.7.7 through\n26.7.11.\n\nAddresses #2112\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.5 <noreply@anthropic.com>",
          "timestamp": "2026-12-24T14:19:55Z",
          "tree_id": "50e7c2bef08d50a202d6b8662f7d71975a730077",
          "url": "https://github.com/endavis/infrafoundry/commit/e510f0afb39d9741bcb8da9df530f92b36a939ee"
        },
        "date": 1798122064658,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 71.90875108541857,
            "unit": "iter/sec",
            "range": "stddev: 0.0008845532789745475",
            "extra": "mean: 13.90651325333304 msec\nrounds: 75"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 11446.118588433119,
            "unit": "iter/sec",
            "range": "stddev: 0.000008802738768156951",
            "extra": "mean: 87.36586051192502 usec\nrounds: 12424"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "4afe5ad56367ec250428a3989139438b01c07a9c",
          "message": "chore: update opnsense-openapi to 0.10.0 (merges PR #2116, addresses #2115, #2113)\n\n0.10.0 percent-encodes path parameters itself. The client now decodes\neach segment after splitting the endpoint, so a value is encoded once on\nthe wire. Callers keep quote(), which stops a \"/\" in a value from adding\na path segment.\n\nIts specs list core/backup/download/{host} as GET, so the\nSPEC_LISTS_POST exemption and the test that pinned it are removed.\n\nIt also resolves pN hotfix versions, so the endpoint check runs on a\nfirewall that reports 26.7.11p3 instead of being skipped.\n\nBREAKING CHANGE: EndpointKind.SPEC_LISTS_POST is removed from\ninfrafoundry.providers.opnsense.endpoints. Code that used it should use\nEndpointKind.STOCK. Commands and configuration files are unchanged.\n\nAddresses #2115\nAddresses #2113\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.6 <noreply@anthropic.com>",
          "timestamp": "2026-12-24T19:27:52Z",
          "tree_id": "aeb41f09501eeff1ae508505f40776a41f5e9c28",
          "url": "https://github.com/endavis/infrafoundry/commit/4afe5ad56367ec250428a3989139438b01c07a9c"
        },
        "date": 1798140531553,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 58.90695089453732,
            "unit": "iter/sec",
            "range": "stddev: 0.0012119028557867955",
            "extra": "mean: 16.975925333333354 msec\nrounds: 63"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9889.835340122892,
            "unit": "iter/sec",
            "range": "stddev: 0.000008200262316286076",
            "extra": "mean: 101.11391803896036 usec\nrounds: 10627"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "cd05db89a714c80757c5a097404080991d03e3f1",
          "message": "docs: mark the opnsense snapshot request as verified live (merges PR #2119, addresses #2107)\n\nA live major upgrade on a ZFS firewall settled the snapshots/add payload,\nso the docs, docstrings and ADR-0059 no longer call it inferred. They now\nsay that activating a snapshot and rolling back are untested. Behavior is\nunchanged: each snapshot is still confirmed through search.\n\nAddresses #2107\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.6 <noreply@anthropic.com>",
          "timestamp": "2026-12-24T23:25:35Z",
          "tree_id": "dfda0645a57c733f775742520d8f833c6f13753d",
          "url": "https://github.com/endavis/infrafoundry/commit/cd05db89a714c80757c5a097404080991d03e3f1"
        },
        "date": 1798154786430,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 66.87342058517513,
            "unit": "iter/sec",
            "range": "stddev: 0.0003685998433770548",
            "extra": "mean: 14.953624194029722 msec\nrounds: 67"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10710.283968917334,
            "unit": "iter/sec",
            "range": "stddev: 0.000006655160007095657",
            "extra": "mean: 93.36820600668786 usec\nrounds: 11354"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "adc6681d8b2837d277a655d2821a04c3ca20127e",
          "message": "fix: support safesearch_providers in opnsense unbound.settings (merges PR #2120, addresses #2118)\n\nOPNsense 26.7.11 replaced the boolean unbound.general.safesearch with a\nlist, safesearch_providers. The new field can now be declared, and\nsafesearch keeps working on earlier releases. Declaring the one the\nfirewall lacks still stops the plan, but the error now names the one to\ndeclare instead.\n\nThe write format is inferred from OPNsense's model source and not tested\nlive.\n\nAddresses #2118\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1sdSA5a8SqXKAx9XPZV\n\nCo-authored-by: Claude Opus 5.6 <noreply@anthropic.com>",
          "timestamp": "2026-12-24T23:36:26Z",
          "tree_id": "412dffcc199f7433f8357d68313a63309a72db6e",
          "url": "https://github.com/endavis/infrafoundry/commit/adc6681d8b2837d277a655d2821a04c3ca20127e"
        },
        "date": 1798155441883,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 65.09375119969395,
            "unit": "iter/sec",
            "range": "stddev: 0.0007249057151131783",
            "extra": "mean: 15.362457710145021 msec\nrounds: 69"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10169.972126125924,
            "unit": "iter/sec",
            "range": "stddev: 0.000007504418482696931",
            "extra": "mean: 98.32868641115272 usec\nrounds: 12054"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "dca119be7048d44b82fed0d38c9d8fab1a1cc0e6",
          "message": "docs: mark the mikrotik routerboard firmware stage as verified live (merges PR #2122, addresses #2121)\n\nThe upgrade command completed both stages on a hardware CRS305 switch.\nRecord the versions and outage times in the provider page and ADR-0037.\n\nAddresses #2121\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1scd4eRDZprcEwGguAg\n\nCo-authored-by: Claude Opus 5.6 <noreply@anthropic.com>",
          "timestamp": "2026-12-25T00:28:54Z",
          "tree_id": "19c424d8521346755ce856b4ab10954e11b32517",
          "url": "https://github.com/endavis/infrafoundry/commit/dca119be7048d44b82fed0d38c9d8fab1a1cc0e6"
        },
        "date": 1798158585356,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 88.23031913865069,
            "unit": "iter/sec",
            "range": "stddev: 0.00023043343954246595",
            "extra": "mean: 11.333972377777949 msec\nrounds: 90"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12024.189139844897,
            "unit": "iter/sec",
            "range": "stddev: 0.000007365930338072653",
            "extra": "mean: 83.16569112226219 usec\nrounds: 15184"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "66dd67a50290cdab5abf64c746792368e0a92fae",
          "message": "feat: manage proxmox backups per vm and lxc container (merges PR #2124, addresses #2103)\n\n* feat: manage proxmox backups per vm and lxc container\n\nA vm or container resource can now declare its backups. A `backup:` block\ngives the guest a job of its own, `backup: false` keeps it out of hand-made\njobs that cover all guests, and a guest without the key is left alone.\n\nA new direct runner, proxmox_backup, works through the Proxmox API after\nTerraform. Proxmox removes the ID of a destroyed guest from the exclude lists,\nso the runner reads the live jobs on every apply and restores the entry of a\nrebuilt guest. Drift detection now merges all direct runners of a provider.\n\nThe ontap-cluster blueprint defaults to no backup; the other Proxmox\nblueprints take a `backup` input that changes nothing by default.\n\nAddresses #2103\n\nCo-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n* fix: keep the proxmox resource references constructor compatible\n\nAddresses #2103\n\nCo-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01NXu1sfYBHs9w8iDPBygBPb\n\n---------\n\nCo-authored-by: Claude Opus 5.6 <noreply@anthropic.com>",
          "timestamp": "2026-12-25T10:55:43Z",
          "tree_id": "b6c6d7e813865eda26f91fb23a1e343241c927bf",
          "url": "https://github.com/endavis/infrafoundry/commit/66dd67a50290cdab5abf64c746792368e0a92fae"
        },
        "date": 1798196194477,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 76.47137016527881,
            "unit": "iter/sec",
            "range": "stddev: 0.000222820384104275",
            "extra": "mean: 13.076789363636138 msec\nrounds: 77"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 12015.032349361456,
            "unit": "iter/sec",
            "range": "stddev: 0.0000065352216717129325",
            "extra": "mean: 83.22907262527225 usec\nrounds: 13191"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "8efeea5cbcf96ebbb15290fe4ae9dd937398028d",
          "message": "feat: restart a hung opnsense firewall with the freebsd software watchdog (merges PR #2125, addresses #2123)\n\nAdd the opt-in system.watchdog singleton. It installs a check script that\nwrites and syncs a file, and runs FreeBSD's watchdogd with the kernel soft\ntimer, so a firewall whose disk hangs panics and reboots.\n\nBoth timer actions are set, because FreeBSD ignores --softtimeout-action.\nThe files are written over SSH, as OPNsense has no API for them, and are\nremoved when the resource is disabled or leaves the YAML.\n\nAddresses #2123\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1scd4eRDZprcEwGguAg\n\nCo-authored-by: Claude Opus 5.6 <noreply@anthropic.com>",
          "timestamp": "2026-12-26T10:31:24Z",
          "tree_id": "acc6319ee23e6c25009005332af38ea6089e7ede",
          "url": "https://github.com/endavis/infrafoundry/commit/8efeea5cbcf96ebbb15290fe4ae9dd937398028d"
        },
        "date": 1798281140887,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 62.0994494333801,
            "unit": "iter/sec",
            "range": "stddev: 0.0005405277983212149",
            "extra": "mean: 16.103202349205908 msec\nrounds: 63"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9962.567642625298,
            "unit": "iter/sec",
            "range": "stddev: 0.000006534933031798987",
            "extra": "mean: 100.37573001978474 usec\nrounds: 10623"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "8951ffc9824fced1d75d42d5495dca5c2814c6cc",
          "message": "fix: register cloud-init tailscale nodes as non-ephemeral in oauth mode (merges PR #2127, addresses #2126)\n\nAn instance that joined the tailnet with an OAuth client secret was registered\nas ephemeral, because that is Tailscale's default for such a key. Tailscale then\ndeleted it 30 to 60 minutes into an outage, and it needed a new login.\n\n`tailscale.ephemeral` is now required with auth.oauth on aws, oci and proxmox.\n`false` appends `?ephemeral=false&preauthorized=true` to the key. `true` renders\nthe same output as before, because changing the key of an existing machine\nchanges its user data and can replace or restart it.\n\nBREAKING CHANGE: a tailscale block with auth.oauth on aws, oci and proxmox\nmust set `ephemeral`. Set `true` on existing machines to keep their user data\nunchanged and `false` on new ones. k3s-cluster on OCI needs `ts_ephemeral`.\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1scd4eRDZprcEwGguAg\n\nCo-authored-by: Claude Opus 5.6 <noreply@anthropic.com>",
          "timestamp": "2026-12-26T15:36:36Z",
          "tree_id": "0c2655012b723e102b4d13728f2f5745ca004d3b",
          "url": "https://github.com/endavis/infrafoundry/commit/8951ffc9824fced1d75d42d5495dca5c2814c6cc"
        },
        "date": 1798299472713,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 55.54389387258202,
            "unit": "iter/sec",
            "range": "stddev: 0.00015046011705578777",
            "extra": "mean: 18.003779178571907 msec\nrounds: 56"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 8713.251829214252,
            "unit": "iter/sec",
            "range": "stddev: 0.000005872009958396359",
            "extra": "mean: 114.76771469489118 usec\nrounds: 9078"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "222f767e527e7238762ae06da01abe4c5a6a99f2",
          "message": "feat: set the device name of opnsense vlans (merges PR #2131, addresses #2129)\n\nAdd an optional device_name to interfaces.vlans. It is sent as vlanif on\ncreate, so both nodes of an HA pair can use the same VLAN device names and\ninterface assignments no longer depend on creation order. Without it the\npayloads and plans are unchanged.\n\nA name OPNsense would refuse (an assigned VLAN, a name already in use, a\nQinQ parent) fails the plan with a clear message; nothing is deleted or\nrecreated to change a name. Bad and duplicate names fail offline\nvalidation, and config migrate exports the live name.\n\nAddresses #2129\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1scd4eRDZprcEwGguAg\n\nCo-authored-by: Claude Opus 5.6 <noreply@anthropic.com>",
          "timestamp": "2026-12-26T18:40:26Z",
          "tree_id": "4f258da462477a935b2cbcf149283fe095b80213",
          "url": "https://github.com/endavis/infrafoundry/commit/222f767e527e7238762ae06da01abe4c5a6a99f2"
        },
        "date": 1798310486365,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 74.92865278695997,
            "unit": "iter/sec",
            "range": "stddev: 0.00018479193176450465",
            "extra": "mean: 13.346029359999818 msec\nrounds: 75"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 10294.124031325962,
            "unit": "iter/sec",
            "range": "stddev: 0.000004608800459498783",
            "extra": "mean: 97.14279689625931 usec\nrounds: 11019"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "647d834921d54280f7584b02c500ca4db3ecada1",
          "message": "fix: send match_client_id of kea dhcpv4 subnets as match-client-id (merges PR #2135, addresses #2132)\n\nOPNsense's model field is hyphenated. The underscore key was ignored on\nwrite and always read back as empty, so client-id matching could not be\nturned off from the config and the plan never settled. The YAML key and\nthe name shown in plans stay match_client_id.\n\nAddresses #2132\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1scd4eRDZprcEwGguAg\n\nCo-authored-by: Claude Opus 5.6 <noreply@anthropic.com>",
          "timestamp": "2026-12-26T21:32:49Z",
          "tree_id": "654c688e96a7df70b628d63dd6763ba364b2383a",
          "url": "https://github.com/endavis/infrafoundry/commit/647d834921d54280f7584b02c500ca4db3ecada1"
        },
        "date": 1798320827950,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 59.511238134992475,
            "unit": "iter/sec",
            "range": "stddev: 0.0003164603337326147",
            "extra": "mean: 16.803548898304676 msec\nrounds: 59"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 9751.358346420982,
            "unit": "iter/sec",
            "range": "stddev: 0.000007599642780092011",
            "extra": "mean: 102.54981557179956 usec\nrounds: 10519"
          }
        ]
      },
      {
        "commit": {
          "author": {
            "email": "6662995+endavis@users.noreply.github.com",
            "name": "Eric Davis",
            "username": "endavis"
          },
          "committer": {
            "email": "noreply@github.com",
            "name": "GitHub",
            "username": "web-flow"
          },
          "distinct": true,
          "id": "9fd0cf9c6433921a1e892cf3ef8b1aaedc3082a8",
          "message": "fix: do not send interface in opnsense kea dhcpv4 subnet writes (merges PR #2136, addresses #2134)\n\nOn OPNsense 26.7 the per-subnet interface field binds the subnet to a\nshared network and is rejected without a match_code, so every write of\nan entry with interface failed. In YAML the key only selects the\ninterfaces Kea listens on and the one auto_collect reads the address\nfrom. It is no longer sent, and a live binding is left alone.\n\nAddresses #2134\n\n\nClaude-Session: https://claude.ai/code/session_01NXu1scd4eRDZprcEwGguAg\n\nCo-authored-by: Claude Opus 5.6 <noreply@anthropic.com>",
          "timestamp": "2026-12-27T00:13:17Z",
          "tree_id": "b17db0dff4211475cbf9b6dbfca697d27a38b64a",
          "url": "https://github.com/endavis/infrafoundry/commit/9fd0cf9c6433921a1e892cf3ef8b1aaedc3082a8"
        },
        "date": 1798330472142,
        "tool": "pytest",
        "benches": [
          {
            "name": "tests/benchmarks/test_bench_config.py::test_bench_config_load_environment",
            "value": 83.28138045836232,
            "unit": "iter/sec",
            "range": "stddev: 0.0003244412159610913",
            "extra": "mean: 12.007485880952272 msec\nrounds: 84"
          },
          {
            "name": "tests/benchmarks/test_placeholder.py::test_import_time",
            "value": 13013.889830800983,
            "unit": "iter/sec",
            "range": "stddev: 0.000004898085797575476",
            "extra": "mean: 76.84097629543646 usec\nrounds: 13837"
          }
        ]
      }
    ]
  }
}