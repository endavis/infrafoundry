---
title: "AWS Provider"
description: "Manage EC2 instances, security groups, EBS volumes and S3 buckets through the official hashicorp/aws Terraform provider"
audience:
  - users
tags:
  - providers
---

# AWS Provider

The AWS provider generates Terraform for the official `hashicorp/aws` provider. It manages EC2 instances, the security groups they use, EBS data volumes, S3 buckets and IAM users, and can adopt resources that already exist.

## Supported Resources

| Type | Terraform resources | Description |
|------|---------------------|-------------|
| `security_group` | `aws_security_group`, `aws_vpc_security_group_ingress_rule`, `aws_vpc_security_group_egress_rule` | Security group with one resource per rule |
| `instance` | `aws_instance`, `aws_ssm_parameter` (data) | EC2 instance with IMDSv2, an encrypted root volume, cloud-init and Tailscale |
| `ebs_volume` | `aws_ebs_volume`, `aws_volume_attachment` | Data volume and its attachment to an instance |
| `bucket` | `aws_s3_bucket`, `aws_s3_bucket_versioning`, `aws_s3_bucket_server_side_encryption_configuration`, `aws_s3_bucket_public_access_block`, `aws_s3_bucket_lifecycle_configuration` | S3 bucket with versioning, encryption and a public access block |
| `iam_user` | `aws_iam_user` | IAM user; `description` becomes a `Description` tag |
| `iam_policy` | `aws_iam_user_policy` | Inline policy on one `iam_user` |
| `iam_access_key` | `aws_iam_access_key` | Access key of one `iam_user`; ID and secret are sensitive outputs |

VPCs and subnets are referenced by ID; the provider does not create them.

## Prerequisites

Credentials are resolved by Terraform's AWS provider, not by InfraFoundry. Use any of the standard sources: `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`, a shared config profile, SSO, or an instance role. Install Terraform or OpenTofu (`foundry doctor` checks).

## Configuration

### Provider Settings

```yaml
name: prod

provider_settings:
  aws:
    region: "us-east-1"     # optional, falls back to AWS_REGION or the shared config
    profile: "default"      # optional, falls back to AWS_PROFILE
```

Only `region` and `profile` are accepted. `access_key`, `secret_key`, `token` and `session_token` are a validation error: keep credentials out of YAML.

With `INFRAFOUNDRY_ALLOW_ENV_OVERRIDE=1`, the `AWS_REGION` and `AWS_PROFILE` environment variables override the two settings.

### Resource Files

Create resource configs under `envs/{env}/aws/`:

```
envs/prod/aws/
├── security_groups.yaml
├── instances.yaml
└── volumes.yaml
```

## Resource Reference

### Security Group

```yaml
security_group:
  - name: web
    description: "Web tier"
    vpc_id: "vpc-0123456789abcdef0"
    ingress:
      - name: ssh
        description: "SSH from the admin network"
        ip_protocol: tcp
        from_port: 22
        to_port: 22
        cidr_ipv4: "192.0.2.0/24"
      - name: https-v6
        ip_protocol: tcp
        from_port: 443
        to_port: 443
        cidr_ipv6: "2001:db8::/32"
    tags:
      Role: web
```

| Field | Required | Description |
|-------|----------|-------------|
| `name` | Yes | Group name; also the Terraform resource name |
| `vpc_id` | Yes | VPC the group belongs to |
| `description` | No | Default `Managed by InfraFoundry`; changing it replaces the group |
| `ingress` | No | List of rules |
| `egress` | No | List of rules. Omitted renders allow-all IPv4 and IPv6 rules; `[]` renders none |
| `tags` | No | Extra tags; `Name` is always set |

Each rule takes:

| Field | Required | Description |
|-------|----------|-------------|
| `name` | Yes | Unique within the group; letters, digits, `_` and `-` |
| `ip_protocol` | Yes | `tcp`, `udp`, `icmp`, `icmpv6`, `-1` (all) or a protocol number |
| `from_port`, `to_port` | tcp and udp | 0-65535 with `from_port <= to_port`; `-1` is allowed for ICMP |
| `cidr_ipv4` or `cidr_ipv6` | Exactly one | A CIDR with no host bits set, of the matching family |
| `description` | No | Rule description |
| `import_id` | No | Security group rule ID to adopt, for example `sgr-0123456789abcdef0` |

A group Terraform creates has no default egress rule, which is why an omitted `egress:` adds allow-all rules. Without them, cloud-init and Tailscale could not reach the network.

### Instance

```yaml
instance:
  - name: app
    ami_ssm_parameter: "/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id"
    instance_type: t3.micro
    subnet_id: "subnet-0123456789abcdef0"
    security_groups:
      - web                          # a declared security_group
      - "sg-0123456789abcdef0"       # or a raw ID
    key_name: deploy
    root_volume_size: 30
    tags:
      Role: app
```

| Field | Required | Description |
|-------|----------|-------------|
| `name` | Yes | Instance name; becomes the `Name` tag |
| `ami` or `ami_ssm_parameter` | Exactly one | A literal AMI ID, or an SSM parameter that holds one |
| `instance_type` | Yes | For example `t3.micro` |
| `subnet_id` | Yes | Subnet ID |
| `security_groups` | No | Declared group names or `sg-` IDs |
| `availability_zone` | No | Must match the zone of any volume attached by name |
| `key_name` | No | EC2 key pair name |
| `associate_public_ip_address` | No | Rendered when set |
| `ipv6_only`, `ipv6_address_count` | No | See [IPv6-only instances](#ipv6-only-instances) |
| `imdsv2_required` | No | Default `true`; `false` allows IMDSv1 |
| `root_volume_size`, `root_volume_type`, `root_volume_encrypted`, `kms_key_id` | No | Root volume; defaults to an encrypted `gp3` volume |
| `replace_on_ami_change` | No | With `ami_ssm_parameter` only. Default `false` |
| `user_data`, `user_data_replace_on_change` | No | See [Cloud-init and Tailscale](#cloud-init-and-tailscale) |
| `tags` | No | Extra tags |
| `import_id` | No | Instance ID to adopt |

With `ami_ssm_parameter`, the instance renders `lifecycle { ignore_changes = [ami] }`. Otherwise each new published image would replace the running instance on the next plan. Set `replace_on_ami_change: true` to opt out.

### EBS Volume

```yaml
ebs_volume:
  - name: data
    availability_zone: us-east-1a
    size: 20
    instance: app                    # or instance_id: "i-0123456789abcdef0"
    device_name: /dev/sdf
```

| Field | Required | Description |
|-------|----------|-------------|
| `name` | Yes | Volume name |
| `availability_zone` | Yes | Never read from the instance, so replacing an instance does not replace the volume |
| `size` | Yes | Size in GiB |
| `instance` or `instance_id` | Exactly one | A declared instance, or a raw ID |
| `type` | No | `gp3` (default), `gp2`, `io1`, `io2`, `st1`, `sc1` or `standard` |
| `encrypted` | No | Default `true` |
| `iops`, `throughput`, `kms_key_id` | No | Rendered when set |
| `device_name` | No | Default `/dev/sdf`; `/dev/sd[f-p]` or `/dev/xvd[f-p]` |
| `prevent_destroy` | No | Default `true`; see [Data volume protection](#data-volume-protection) |
| `tags` | No | Extra tags |
| `import_id` | No | Volume ID to adopt |
| `attachment_import_id` | No | Attachment to adopt, `<device>:<volume-id>:<instance-id>`, for example `/dev/sdf:vol-0123456789abcdef0:i-0123456789abcdef0` |

### S3 Bucket

```yaml
bucket:
  - name: example-tfstate-bucket
    versioning: true
    lifecycle:
      - name: expire-old-versions
        target: previous-object-versions
        time_amount: 90
```

Then point another environment's `settings.yaml` at it. Lock-file locking (`use_lockfile`) needs Terraform 1.10 or later and no DynamoDB table:

```yaml
backend:
  type: s3
  s3:
    bucket: example-tfstate-bucket
    key: prod/terraform.tfstate
    region: us-east-1
    use_lockfile: true
```

| Field | Required | Description |
|-------|----------|-------------|
| `name` | Yes | The bucket name. 3 to 63 characters of lowercase letters, digits and `-`; starts with a letter and ends with a letter or digit. Dots are not accepted, and neither are the reserved prefixes `xn--`, `sthree-`, `amzn-s3-demo-` and suffixes `-s3alias`, `--ol-s3`, `--x-s3`, `--table-s3` |
| `versioning` | No | Default `true` (`Enabled`); `false` renders `Suspended`, never `Disabled` |
| `kms_key_id` | No | Encrypts with this KMS key (`aws:kms`, bucket key on). Default is `AES256` |
| `public_access_block` | No | `true` (default) blocks everything; a mapping of `block_public_acls`, `block_public_policy`, `ignore_public_acls` and `restrict_public_buckets` (each default `true`). Disabling every flag is a warning |
| `force_destroy` | No | Default `false` |
| `prevent_destroy` | No | Default `true`; see [Bucket protection](#bucket-protection) |
| `region` | No | Rendered as `region` on every resource of the bucket |
| `tags` | No | Extra tags; `Name` is always set |
| `lifecycle` | No | List of rules, below |
| `import_id` | No | Bucket name to adopt |

A lifecycle rule takes `name` (the rule ID, up to 255 characters, unique), `action` (`DELETE`, default, or `ABORT`), `target`, `time_amount` (a positive number of days), `time_unit` (only `DAYS`), `prefix` and `enabled` (default `true`).

| `action` / `target` | Renders |
|---------------------|---------|
| `DELETE` / `objects` (default) | `expiration { days }` |
| `DELETE` / `previous-object-versions` | `noncurrent_version_expiration { noncurrent_days }`; a warning when `versioning` is `false` |
| `ABORT` / `multipart-uploads` | `abort_incomplete_multipart_upload { days_after_initiation }` |

Storage-class transitions (`ARCHIVE`, `INFREQUENT_ACCESS`) are not supported and are rejected.

#### Bucket for Terraform state

A bucket that holds Terraform state for other environments. Create it from an environment that keeps a local backend, then point the other environments' backend at it with the existing backend fields.

```yaml
bucket:
  - name: example-tfstate-bucket
    versioning: true
    lifecycle:
      - name: expire-old-state-versions
        target: previous-object-versions
        time_amount: 90
```

### IAM User, Policy and Access Key

```yaml
iam_user:
  - name: svc-backup
    description: Backup writer
iam_policy:
  - name: backup-access
    user: svc-backup
    statements:
      - sid: ListBucket
        actions: [s3:ListBucket]
        resources: [arn:aws:s3:::example-tfstate-bucket]
      - sid: ReadWrite
        actions: [s3:GetObject, s3:PutObject]
        resources: [arn:aws:s3:::example-tfstate-bucket/*]
iam_access_key:
  - name: backup
    user: svc-backup
```

All three render into `iam.tf`. `iam_policy` and `iam_access_key` depend on the `iam_user` they name.

`iam_user`:

| Field | Required | Description |
|-------|----------|-------------|
| `name` | Yes | The user name. Up to 64 characters matching `^[A-Za-z][A-Za-z0-9_-]*$` |
| `description` | No | Rendered as the `Description` tag; `aws_iam_user` has no description argument. IAM tag values accept only letters, numbers, spaces and `_ . : / = + - @` (so no commas or semicolons) and at most 256 characters; validation rejects anything else before Terraform runs |
| `tags` | No | Extra tags, a mapping of text to text. Keys (at most 128 characters) and values (at most 256) accept only the same characters as `description` |

`iam_policy` (an inline policy, `aws_iam_user_policy`, on one user):

| Field | Required | Description |
|-------|----------|-------------|
| `name` | Yes | The policy name. Up to 128 characters matching `^[A-Za-z][A-Za-z0-9_-]*$` |
| `user` | Yes | Name of a declared `iam_user` |
| `statements` | Yes | Non-empty list of statements, below |

A statement takes `sid` (optional), `effect` (`Allow`, default, or `Deny`), `actions` and `resources` (each a non-empty list of non-empty strings). Other keys are rejected. The provider builds the policy document (`Version` `2012-10-17`) and renders it with `jsonencode`; a literal `${...}` in a value is escaped so Terraform does not interpolate it.

`iam_access_key`:

| Field | Required | Description |
|-------|----------|-------------|
| `name` | Yes | Names the key's outputs |
| `user` | Yes | Name of a declared `iam_user` |

#### IAM access key outputs

| Output | Sensitive | Description |
|--------|-----------|-------------|
| `iam_access_key_<name>_id` | Yes | Access key ID |
| `iam_access_key_<name>_secret` | Yes | Secret access key |

`<name>` is the key's resource name with `-` replaced by `_`. A name that cannot match `^[a-z][a-z0-9_]*$` produces a validation warning, since it cannot be used in an `outputs.aws.*` reference.

!!! danger "The secret is stored in Terraform state"
    The secret access key is kept in plaintext in the Terraform state of this provider, and again in the state of any provider that consumes it. Use an encrypted remote backend.

Another provider takes the values with an `outputs.aws.<output>` reference ([ADR-0029](../decisions/0029-providers-consume-other-providers-terraform-outputs-through-outputs-references.md)), for example in a Kubernetes secret:

```yaml
secrets:
  - name: backup-s3
    config:
      namespace: backup
      string_data_secrets:
        AWS_ACCESS_KEY_ID: outputs.aws.iam_access_key_backup_id
        AWS_SECRET_ACCESS_KEY: outputs.aws.iam_access_key_backup_secret
```

See [Kubernetes Secrets](kubernetes.md#secrets) for the rules.

Not supported: `path`, `permissions_boundary`, `force_destroy`, access key status, managed policies, groups and roles.

## IPv6-only instances

`ipv6_only: true` renders:

- `ipv6_address_count` (default 1) and `associate_public_ip_address = false`
- `metadata_options { http_protocol_ipv6 = "enabled" }`, so the instance metadata service is reachable over IPv6
- `private_dns_name_options { hostname_type = "resource-name" }`, because IP-based hostnames need IPv4
- `enable_resource_name_dns_aaaa_record = true` in the same block, so the resource name resolves to the instance's IPv6 address

It conflicts with `associate_public_ip_address: true`. `ipv6_address_count` alone also works on a dual-stack subnet. The subnet must have an IPv6 CIDR.

## Cloud-init and Tailscale

An instance takes one of:

- `cloud_init_snippets`: snippet names merged into a `#cloud-config` document, rendered as `user_data`.
- `tailscale:` block: renders the Tailscale cloud-init module and passes its output as `user_data_base64`. The auth secret becomes a sensitive Terraform variable filled from the environment's secrets. With OAuth auth, destroying the instance also removes its tailnet device; see [Removing the tailnet device on destroy or replace](tailscale.md#removing-the-tailnet-device-on-destroy-or-replace). With `auth.oauth`, `tailscale.ephemeral` is required (`true` for an existing instance, `false` for a new one); see [Migrating existing instances](tailscale.md#migrating-existing-instances).
- `user_data`: a raw string.

`user_data_replace_on_change: true` replaces the instance when its user data changes; by default it does not.

## Adopting existing resources

Set `import_id` on a security group, instance, volume or bucket and `foundry infra plan` renders a Terraform `import {}` block for it. Rules and attachments are separate resources, so adopt them with a rule's `import_id` and a volume's `attachment_import_id`. Without them, adopting a group that already has rules would try to create duplicates.

- An adopted instance needs an `ami:` that matches its current image, or Terraform replaces it. An `ami_ssm_parameter` is safe because of `ignore_changes`.
- A volume still attached to an unmanaged instance must be detached before it can be attached to a new instance. This is the replace-the-instance flow: adopt the volume, remove the old instance, then apply.

- A bucket's `import_id` adopts only the bucket. Versioning, encryption, public access block and lifecycle are separate resources that Terraform writes in full, so applying them overwrites the adopted bucket's existing settings of those kinds. Match them in YAML first.

## Data volume protection

`prevent_destroy` defaults to `true`. The volume renders `lifecycle { prevent_destroy = true }` and its attachment sets `stop_instance_before_detaching = true`. On `foundry infra destroy`, a protected volume is removed from Terraform state and left in AWS, and the attachment is destroyed so the volume is detached. Set `prevent_destroy: false` to have destroy delete the volume.

## Bucket protection

`prevent_destroy` defaults to `true` and the bucket renders `lifecycle { prevent_destroy = true }`. On `foundry infra destroy`, a protected bucket and its four companion resources are removed from Terraform state and left in AWS. Set `prevent_destroy: false` to have destroy delete it; the bucket must then be empty, unless `force_destroy: true`.

## Validation

`foundry infra doctor` and the validation at the start of `foundry infra plan` check configuration only and make no AWS API call; the `terraform plan` that follows reads AWS. The checks reject credentials in settings, malformed or wrong-family CIDRs, a rule with both or neither CIDR, bad ports or protocols, duplicate rule names, unknown security group or instance references, a missing or doubled AMI source, mismatched availability zones, bad device names, invalid bucket names, bad lifecycle rules and unsupported transitions, an IAM policy or key naming an undeclared `iam_user`, bad IAM names, and malformed policy statements. A key name unusable in an `outputs.aws.*` reference is a warning. A missing region is a warning.

## Generated Files

```
generated/{env}/terraform/aws/
├── provider.tf
├── variables.tf
├── security_groups.tf
├── instances.tf
├── ebs_volumes.tf
├── s3_buckets.tf
├── iam.tf
└── outputs.tf
```

Outputs: `security_group_ids`, `instance_ids`, `instance_private_ips`, `instance_public_ips`, `instance_ipv6_addresses` and `ebs_volume_ids`, `bucket_names` and `bucket_arns`, each keyed by resource name. With `iam_access_key`, each key adds the sensitive `iam_access_key_<name>_id` and `iam_access_key_<name>_secret`.

## Out of scope

VPCs, subnets and route tables, load balancers, IAM groups, roles and managed policies, Elastic IPs, Auto Scaling groups, and Ansible post-configuration. Credentials are never accepted in YAML.

See [ADR-0021](../decisions/0021-aws-provider-generates-hashicorpaws-terraform-with-credentials-from-the-standard-aws-chain.md).
