"""Unit tests for Kubernetes template rendering."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from infrafoundry.core.provider import ResourceConfig
from infrafoundry.providers.kubernetes import KubernetesProvider


@pytest.fixture
def provider(tmp_path: Path) -> KubernetesProvider:
    """Create a KubernetesProvider for template testing."""
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    p = KubernetesProvider(config_dir, output_dir)
    p.set_environment("test")
    return p


class TestProviderTemplate:
    """Tests for provider.tf.j2 template."""

    def test_renders_kubernetes_provider_block(self, provider: KubernetesProvider) -> None:
        """Test provider template renders Kubernetes provider configuration."""
        content = provider.render_template(
            "kubernetes/provider.tf.j2", {"has_helm_releases": False}
        )
        assert 'provider "kubernetes"' in content
        assert "hashicorp/kubernetes" in content
        assert "~> 2.23" in content
        # Verify pathexpand is used for kubeconfig
        assert "pathexpand(var.kubeconfig_path)" in content

    def test_includes_helm_provider_when_releases_exist(self, provider: KubernetesProvider) -> None:
        """Test provider template includes Helm when releases exist."""
        content = provider.render_template("kubernetes/provider.tf.j2", {"has_helm_releases": True})
        assert "hashicorp/helm" in content
        assert 'provider "helm"' in content
        assert "~> 2.12" in content

    def test_excludes_helm_provider_without_releases(self, provider: KubernetesProvider) -> None:
        """Test provider template excludes Helm when no releases."""
        content = provider.render_template(
            "kubernetes/provider.tf.j2", {"has_helm_releases": False}
        )
        assert "hashicorp/helm" not in content
        assert 'provider "helm"' not in content


class TestSecretsTemplate:
    """Tests for secrets.tf.j2 template."""

    def test_renders_opaque_secret(self, provider: KubernetesProvider) -> None:
        """Test rendering an Opaque secret."""
        secrets = [
            ResourceConfig(
                name="my-secret",
                type="secrets",
                provider="kubernetes",
                config={
                    "namespace": "default",
                    "type": "Opaque",
                    "data": {"key": "dmFsdWU="},
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/secrets.tf.j2", {"secrets": secrets, "dependency_refs": []}
        )
        assert 'resource "kubernetes_secret" "my_secret"' in content
        assert 'type = "Opaque"' in content
        assert '"key" = "dmFsdWU="' in content

    def test_renders_tls_secret(self, provider: KubernetesProvider) -> None:
        """Test rendering a TLS secret."""
        secrets = [
            ResourceConfig(
                name="tls-secret",
                type="secrets",
                provider="kubernetes",
                config={
                    "namespace": "default",
                    "type": "kubernetes.io/tls",
                    "data": {"tls.crt": "Y2VydA==", "tls.key": "a2V5"},
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/secrets.tf.j2", {"secrets": secrets, "dependency_refs": []}
        )
        assert 'type = "kubernetes.io/tls"' in content

    def test_renders_secret_with_labels(self, provider: KubernetesProvider) -> None:
        """Test secret with labels and annotations."""
        secrets = [
            ResourceConfig(
                name="labeled-secret",
                type="secrets",
                provider="kubernetes",
                config={
                    "labels": {"app": "myapp"},
                    "annotations": {"managed-by": "infrafoundry"},
                    "data": {"key": "value"},
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/secrets.tf.j2", {"secrets": secrets, "dependency_refs": []}
        )
        assert '"app" = "myapp"' in content
        assert '"managed-by" = "infrafoundry"' in content

    @staticmethod
    def _render_secret(provider: KubernetesProvider, config: dict[str, Any]) -> str:
        secrets = [
            ResourceConfig(name="my-secret", type="secrets", provider="kubernetes", config=config)
        ]
        return provider.render_template(
            "kubernetes/secrets.tf.j2", {"secrets": secrets, "dependency_refs": []}
        )

    def test_string_data_renders_plain_values(self, provider: KubernetesProvider) -> None:
        """string_data values are plain strings; the provider does the encoding."""
        content = self._render_secret(provider, {"string_data": {"k": "v"}})
        assert '"k" = "v"' in content
        assert "base64encode" not in content
        assert len(re.findall(r"^\s*data = \{", content, re.MULTILINE)) == 1

    def test_data_and_string_data_render_without_redefined_attribute(
        self, provider: KubernetesProvider
    ) -> None:
        """data goes to binary_data and string_data to data, each argument set once."""
        content = self._render_secret(
            provider, {"data": {"a": "YQ=="}, "string_data": {"b": "plain"}}
        )
        assert len(re.findall(r"^\s*data = \{", content, re.MULTILINE)) == 1
        assert '"a" = "YQ=="' in content
        assert '"b" = "plain"' in content

    def test_string_data_overrides_data_on_same_key(self, provider: KubernetesProvider) -> None:
        """string_data wins over data for a duplicate key, as in Kubernetes."""
        content = self._render_secret(provider, {"data": {"k": "a"}, "string_data": {"k": "b"}})
        assert content.count('"k" = "b"') == 1
        assert '"k" = "a"' not in content

    def test_data_renders_to_binary_data(self, provider: KubernetesProvider) -> None:
        """data holds base64 text and goes to binary_data, not data."""
        content = self._render_secret(provider, {"data": {"k": "dmFsdWU="}})
        assert re.search(r'^\s*binary_data = \{\n\s*"k" = "dmFsdWU="', content, re.MULTILINE)
        assert not re.search(r"^\s*data = \{", content, re.MULTILINE)

    def test_string_data_renders_to_data_only(self, provider: KubernetesProvider) -> None:
        """string_data goes to the provider's data argument; no binary_data block."""
        content = self._render_secret(provider, {"string_data": {"k": "plain"}})
        assert re.search(r'^\s*data = \{\n\s*"k" = "plain"', content, re.MULTILINE)
        assert "binary_data" not in content

    def test_data_and_string_data_render_separate_arguments(
        self, provider: KubernetesProvider
    ) -> None:
        """Both fields together render binary_data and data with their own keys."""
        content = self._render_secret(
            provider, {"data": {"a": "YQ=="}, "string_data": {"b": "plain"}}
        )
        binary = content[content.index("binary_data = {") :].split("}")[0]
        plain = content[content.index("  data = {") :].split("}")[0]
        assert '"a" = "YQ=="' in binary
        assert '"b" = "plain"' not in binary
        assert '"b" = "plain"' in plain
        assert '"a" = "YQ=="' not in plain


class TestIngressTemplate:
    """Tests for ingress.tf.j2 template."""

    def test_renders_basic_ingress(self, provider: KubernetesProvider) -> None:
        """Test basic ingress rendering."""
        ingresses = [
            ResourceConfig(
                name="web-ingress",
                type="ingresses",
                provider="kubernetes",
                config={
                    "ingress_class_name": "nginx",
                    "rules": [
                        {
                            "host": "example.com",
                            "paths": [
                                {
                                    "path": "/",
                                    "path_type": "Prefix",
                                    "backend": {
                                        "service": {
                                            "name": "web-svc",
                                            "port": {"number": 80},
                                        }
                                    },
                                }
                            ],
                        }
                    ],
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/ingress.tf.j2", {"ingresses": ingresses, "dependency_refs": []}
        )
        assert 'resource "kubernetes_ingress_v1" "web_ingress"' in content
        assert 'ingress_class_name = "nginx"' in content
        assert 'host = "example.com"' in content
        assert 'path      = "/"' in content
        assert "number = 80" in content

    def test_renders_ingress_with_tls(self, provider: KubernetesProvider) -> None:
        """Test ingress with TLS configuration."""
        ingresses = [
            ResourceConfig(
                name="tls-ingress",
                type="ingresses",
                provider="kubernetes",
                config={
                    "tls": [{"hosts": ["example.com"], "secret_name": "tls-secret"}],
                    "rules": [
                        {
                            "host": "example.com",
                            "paths": [
                                {
                                    "path": "/",
                                    "backend": {"service": {"name": "svc", "port": {"number": 80}}},
                                }
                            ],
                        }
                    ],
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/ingress.tf.j2", {"ingresses": ingresses, "dependency_refs": []}
        )
        assert "tls {" in content
        assert 'secret_name = "tls-secret"' in content


class TestPVCTemplate:
    """Tests for pvc.tf.j2 template."""

    def test_renders_basic_pvc(self, provider: KubernetesProvider) -> None:
        """Test basic PVC rendering."""
        pvcs = [
            ResourceConfig(
                name="data-pvc",
                type="persistentvolumeclaims",
                provider="kubernetes",
                config={
                    "storage": "5Gi",
                    "access_modes": ["ReadWriteOnce"],
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/pvc.tf.j2", {"pvcs": pvcs, "dependency_refs": []}
        )
        assert 'resource "kubernetes_persistent_volume_claim" "data_pvc"' in content
        assert 'storage = "5Gi"' in content
        assert '"ReadWriteOnce"' in content

    def test_renders_pvc_with_storage_class(self, provider: KubernetesProvider) -> None:
        """Test PVC with storage class."""
        pvcs = [
            ResourceConfig(
                name="fast-pvc",
                type="persistentvolumeclaims",
                provider="kubernetes",
                config={
                    "storage": "10Gi",
                    "storage_class_name": "fast-ssd",
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/pvc.tf.j2", {"pvcs": pvcs, "dependency_refs": []}
        )
        assert 'storage_class_name = "fast-ssd"' in content


class TestJobTemplate:
    """Tests for jobs.tf.j2 template."""

    def test_renders_basic_job(self, provider: KubernetesProvider) -> None:
        """Test basic job rendering."""
        jobs = [
            ResourceConfig(
                name="init-job",
                type="jobs",
                provider="kubernetes",
                config={
                    "containers": [
                        {"name": "init", "image": "busybox", "command": ["echo", "hello"]}
                    ],
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/jobs.tf.j2", {"jobs": jobs, "dependency_refs": []}
        )
        assert 'resource "kubernetes_job" "init_job"' in content
        assert 'restart_policy = "Never"' in content
        assert 'image = "busybox"' in content

    def test_renders_job_with_backoff_limit(self, provider: KubernetesProvider) -> None:
        """Test job with backoff limit."""
        jobs = [
            ResourceConfig(
                name="retry-job",
                type="jobs",
                provider="kubernetes",
                config={
                    "backoff_limit": 5,
                    "containers": [{"name": "task", "image": "app:latest"}],
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/jobs.tf.j2", {"jobs": jobs, "dependency_refs": []}
        )
        assert "backoff_limit = 5" in content

    def test_job_uses_config_namespace(self, provider: KubernetesProvider) -> None:
        """config.namespace is rendered rather than always using default."""
        res = [
            ResourceConfig(
                name="batch-job",
                type="jobs",
                provider="kubernetes",
                config={
                    "namespace": "batch",
                    "containers": [{"name": "task", "image": "app:latest"}],
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/jobs.tf.j2", {"jobs": res, "dependency_refs": []}
        )
        assert 'namespace = "batch"' in content

    def test_job_namespace_defaults_to_default(self, provider: KubernetesProvider) -> None:
        """Without config.namespace the default namespace is used."""
        res = [
            ResourceConfig(
                name="batch-job",
                type="jobs",
                provider="kubernetes",
                config={"containers": [{"name": "task", "image": "app:latest"}]},
            )
        ]
        content = provider.render_template(
            "kubernetes/jobs.tf.j2", {"jobs": res, "dependency_refs": []}
        )
        assert 'namespace = "default"' in content


class TestCronJobTemplate:
    """Tests for cronjobs.tf.j2 template."""

    def test_renders_basic_cronjob(self, provider: KubernetesProvider) -> None:
        """Test basic cron job rendering."""
        cronjobs = [
            ResourceConfig(
                name="hourly-task",
                type="cronjobs",
                provider="kubernetes",
                config={
                    "schedule": "0 * * * *",
                    "containers": [{"name": "task", "image": "task:latest"}],
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/cronjobs.tf.j2", {"cronjobs": cronjobs, "dependency_refs": []}
        )
        assert 'resource "kubernetes_cron_job_v1" "hourly_task"' in content
        assert 'schedule = "0 * * * *"' in content

    def test_renders_cronjob_with_concurrency_policy(self, provider: KubernetesProvider) -> None:
        """Test cron job with concurrency policy."""
        cronjobs = [
            ResourceConfig(
                name="serial-task",
                type="cronjobs",
                provider="kubernetes",
                config={
                    "schedule": "*/5 * * * *",
                    "concurrency_policy": "Forbid",
                    "containers": [{"name": "task", "image": "task:latest"}],
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/cronjobs.tf.j2", {"cronjobs": cronjobs, "dependency_refs": []}
        )
        assert 'concurrency_policy = "Forbid"' in content

    def test_cronjob_renders_timezone_attribute(self, provider: KubernetesProvider) -> None:
        """The provider attribute is `timezone`, not `time_zone`."""
        cronjobs = [
            ResourceConfig(
                name="tz-task",
                type="cronjobs",
                provider="kubernetes",
                config={
                    "schedule": "0 3 * * *",
                    "timezone": "Europe/Madrid",
                    "containers": [{"name": "task", "image": "task:latest"}],
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/cronjobs.tf.j2", {"cronjobs": cronjobs, "dependency_refs": []}
        )
        assert 'timezone = "Europe/Madrid"' in content
        assert "time_zone" not in content

    def test_cronjob_without_timezone_renders_no_timezone(
        self, provider: KubernetesProvider
    ) -> None:
        """No timezone key means no timezone line."""
        cronjobs = [
            ResourceConfig(
                name="plain-task",
                type="cronjobs",
                provider="kubernetes",
                config={
                    "schedule": "0 3 * * *",
                    "containers": [{"name": "task", "image": "task:latest"}],
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/cronjobs.tf.j2", {"cronjobs": cronjobs, "dependency_refs": []}
        )
        assert "timezone" not in content
        assert "time_zone" not in content

    def test_cronjob_uses_config_namespace(self, provider: KubernetesProvider) -> None:
        """config.namespace is rendered rather than always using default."""
        res = [
            ResourceConfig(
                name="batch-cron",
                type="cronjobs",
                provider="kubernetes",
                config={
                    "namespace": "batch",
                    "schedule": "0 * * * *",
                    "containers": [{"name": "task", "image": "app:latest"}],
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/cronjobs.tf.j2", {"cronjobs": res, "dependency_refs": []}
        )
        assert 'namespace = "batch"' in content

    def test_cronjob_namespace_defaults_to_default(self, provider: KubernetesProvider) -> None:
        """Without config.namespace the default namespace is used."""
        res = [
            ResourceConfig(
                name="batch-cron",
                type="cronjobs",
                provider="kubernetes",
                config={
                    "schedule": "0 * * * *",
                    "containers": [{"name": "task", "image": "app:latest"}],
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/cronjobs.tf.j2", {"cronjobs": res, "dependency_refs": []}
        )
        assert 'namespace = "default"' in content


class TestRBACTemplate:
    """Tests for rbac.tf.j2 template."""

    def test_renders_service_account(self, provider: KubernetesProvider) -> None:
        """Test service account rendering."""
        content = provider.render_template(
            "kubernetes/rbac.tf.j2",
            {
                "serviceaccounts": [
                    ResourceConfig(
                        name="app-sa",
                        type="serviceaccounts",
                        provider="kubernetes",
                        config={"namespace": "default"},
                    )
                ],
                "roles": [],
                "rolebindings": [],
                "clusterroles": [],
                "clusterrolebindings": [],
                "sa_dependency_refs": [],
                "role_dependency_refs": [],
                "rolebinding_dependency_refs": [],
                "clusterrole_dependency_refs": [],
                "clusterrolebinding_dependency_refs": [],
            },
        )
        assert 'resource "kubernetes_service_account" "app_sa"' in content

    def test_renders_role_with_rules(self, provider: KubernetesProvider) -> None:
        """Test role rendering with rules."""
        content = provider.render_template(
            "kubernetes/rbac.tf.j2",
            {
                "serviceaccounts": [],
                "roles": [
                    ResourceConfig(
                        name="pod-reader",
                        type="roles",
                        provider="kubernetes",
                        config={
                            "namespace": "default",
                            "rules": [
                                {
                                    "api_groups": [""],
                                    "resources": ["pods"],
                                    "verbs": ["get", "list", "watch"],
                                }
                            ],
                        },
                    )
                ],
                "rolebindings": [],
                "clusterroles": [],
                "clusterrolebindings": [],
                "sa_dependency_refs": [],
                "role_dependency_refs": [],
                "rolebinding_dependency_refs": [],
                "clusterrole_dependency_refs": [],
                "clusterrolebinding_dependency_refs": [],
            },
        )
        assert 'resource "kubernetes_role" "pod_reader"' in content
        assert 'api_groups = [""]' in content
        assert 'resources  = ["pods"]' in content
        assert 'verbs      = ["get", "list", "watch"]' in content

    def test_renders_role_binding(self, provider: KubernetesProvider) -> None:
        """Test role binding rendering."""
        content = provider.render_template(
            "kubernetes/rbac.tf.j2",
            {
                "serviceaccounts": [],
                "roles": [],
                "rolebindings": [
                    ResourceConfig(
                        name="read-pods-binding",
                        type="rolebindings",
                        provider="kubernetes",
                        config={
                            "namespace": "default",
                            "role_ref": {"kind": "Role", "name": "pod-reader"},
                            "subjects": [{"kind": "ServiceAccount", "name": "app-sa"}],
                        },
                    )
                ],
                "clusterroles": [],
                "clusterrolebindings": [],
                "sa_dependency_refs": [],
                "role_dependency_refs": [],
                "rolebinding_dependency_refs": [],
                "clusterrole_dependency_refs": [],
                "clusterrolebinding_dependency_refs": [],
            },
        )
        assert 'resource "kubernetes_role_binding" "read_pods_binding"' in content
        assert "role_ref {" in content
        assert 'kind      = "Role"' in content
        assert 'name      = "pod-reader"' in content
        assert 'kind      = "ServiceAccount"' in content

    def test_renders_cluster_role(self, provider: KubernetesProvider) -> None:
        """Test cluster role rendering."""
        content = provider.render_template(
            "kubernetes/rbac.tf.j2",
            {
                "serviceaccounts": [],
                "roles": [],
                "rolebindings": [],
                "clusterroles": [
                    ResourceConfig(
                        name="node-reader",
                        type="clusterroles",
                        provider="kubernetes",
                        config={
                            "rules": [
                                {
                                    "api_groups": [""],
                                    "resources": ["nodes"],
                                    "verbs": ["get", "list"],
                                }
                            ],
                        },
                    )
                ],
                "clusterrolebindings": [],
                "sa_dependency_refs": [],
                "role_dependency_refs": [],
                "rolebinding_dependency_refs": [],
                "clusterrole_dependency_refs": [],
                "clusterrolebinding_dependency_refs": [],
            },
        )
        assert 'resource "kubernetes_cluster_role" "node_reader"' in content


class TestHelmReleaseTemplate:
    """Tests for helm_releases.tf.j2 template."""

    def test_renders_basic_helm_release(self, provider: KubernetesProvider) -> None:
        """Test basic helm release rendering."""
        releases = [
            ResourceConfig(
                name="nginx-ingress",
                type="helm_releases",
                provider="kubernetes",
                config={
                    "chart": "ingress-nginx",
                    "repository": "https://kubernetes.github.io/ingress-nginx",
                    "version": "4.8.3",
                    "namespace": "ingress",
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/helm_releases.tf.j2", {"helm_releases": releases, "dependency_refs": []}
        )
        assert 'resource "helm_release" "nginx_ingress"' in content
        assert 'chart      = "ingress-nginx"' in content
        assert 'repository = "https://kubernetes.github.io/ingress-nginx"' in content
        assert 'version    = "4.8.3"' in content

    def test_renders_helm_release_with_values(self, provider: KubernetesProvider) -> None:
        """Test helm release with values."""
        releases = [
            ResourceConfig(
                name="cert-manager",
                type="helm_releases",
                provider="kubernetes",
                config={
                    "chart": "cert-manager",
                    "repository": "https://charts.jetstack.io",
                    "namespace": "cert-manager",
                    "create_namespace": True,
                    "values": {"installCRDs": True, "replicaCount": 2},
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/helm_releases.tf.j2", {"helm_releases": releases, "dependency_refs": []}
        )
        assert "create_namespace = true" in content
        # A string literal, not a heredoc, so ``${...}`` and a line ``EOT`` stay literal (#2045)
        assert 'values = ["installCRDs: true\\nreplicaCount: 2\\n"]' in content
        assert "installCRDs:" in content

    def test_renders_helm_release_with_set(self, provider: KubernetesProvider) -> None:
        """Test helm release with set values."""
        releases = [
            ResourceConfig(
                name="prometheus",
                type="helm_releases",
                provider="kubernetes",
                config={
                    "chart": "prometheus",
                    "repository": "https://prometheus-community.github.io/helm-charts",
                    "set": [
                        {"name": "server.replicaCount", "value": "2"},
                        {"name": "alertmanager.enabled", "value": "false"},
                    ],
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/helm_releases.tf.j2", {"helm_releases": releases, "dependency_refs": []}
        )
        assert "set {" in content
        assert 'name  = "server.replicaCount"' in content
        assert 'value = "2"' in content


class TestManifestsTemplate:
    """Tests for manifests.tf.j2 template."""

    def test_renders_basic_manifest(self, provider: KubernetesProvider) -> None:
        """Test basic custom manifest rendering."""
        manifests = [
            ResourceConfig(
                name="my-custom-resource",
                type="manifests",
                provider="kubernetes",
                config={
                    "manifest": {
                        "apiVersion": "example.com/v1",
                        "kind": "CustomResource",
                        "metadata": {
                            "name": "my-resource",
                            "namespace": "default",
                        },
                        "spec": {
                            "key": "value",
                        },
                    },
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/manifests.tf.j2", {"manifests": manifests, "dependency_refs": []}
        )
        assert 'resource "kubernetes_manifest" "my_custom_resource"' in content
        assert '"apiVersion" = "example.com/v1"' in content
        assert '"kind"       = "CustomResource"' in content
        assert '"name"      = "my-resource"' in content
        assert '"namespace" = "default"' in content

    def test_renders_tailscale_connector(self, provider: KubernetesProvider) -> None:
        """Test Tailscale Connector CRD rendering."""
        manifests = [
            ResourceConfig(
                name="oci-subnet-router",
                type="manifests",
                provider="kubernetes",
                config={
                    "manifest": {
                        "apiVersion": "tailscale.com/v1alpha1",
                        "kind": "Connector",
                        "metadata": {
                            "name": "oci-subnet-router",
                            "namespace": "tailscale",
                        },
                        "spec": {
                            "hostname": "oci-k3s-subnet-router",
                            "subnetRouter": {
                                "advertiseRoutes": ["192.0.2.0/24"],
                            },
                            "tags": ["tag:k8s"],
                        },
                    },
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/manifests.tf.j2", {"manifests": manifests, "dependency_refs": []}
        )
        assert 'resource "kubernetes_manifest" "oci_subnet_router"' in content
        assert '"apiVersion" = "tailscale.com/v1alpha1"' in content
        assert '"kind"       = "Connector"' in content
        assert "hostname:" in content
        assert "oci-k3s-subnet-router" in content
        assert "192.0.2.0/24" in content

    def test_renders_manifest_with_labels(self, provider: KubernetesProvider) -> None:
        """Test manifest with labels and annotations."""
        manifests = [
            ResourceConfig(
                name="labeled-resource",
                type="manifests",
                provider="kubernetes",
                config={
                    "manifest": {
                        "apiVersion": "example.com/v1",
                        "kind": "CustomResource",
                        "metadata": {
                            "name": "labeled",
                            "labels": {"app": "myapp", "env": "prod"},
                            "annotations": {"managed-by": "infrafoundry"},
                        },
                        "spec": {"enabled": True},
                    },
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/manifests.tf.j2", {"manifests": manifests, "dependency_refs": []}
        )
        assert '"app" = "myapp"' in content
        assert '"env" = "prod"' in content
        assert '"managed-by" = "infrafoundry"' in content

    def test_renders_manifest_without_namespace(self, provider: KubernetesProvider) -> None:
        """Test cluster-scoped manifest without namespace."""
        manifests = [
            ResourceConfig(
                name="cluster-resource",
                type="manifests",
                provider="kubernetes",
                config={
                    "manifest": {
                        "apiVersion": "example.com/v1",
                        "kind": "ClusterResource",
                        "metadata": {
                            "name": "global-config",
                        },
                        "spec": {"global": True},
                    },
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/manifests.tf.j2", {"manifests": manifests, "dependency_refs": []}
        )
        assert '"name"      = "global-config"' in content
        # Should not have namespace line
        assert '"namespace"' not in content

    def test_renders_manifest_with_helm_depends_on(self, provider: KubernetesProvider) -> None:
        """Test manifest with automatic depends_on for Helm releases via dependency_refs."""
        manifests = [
            ResourceConfig(
                name="my-crd",
                type="manifests",
                provider="kubernetes",
                config={
                    "manifest": {
                        "apiVersion": "example.com/v1",
                        "kind": "CustomResource",
                        "metadata": {"name": "my-crd"},
                        "spec": {},
                    },
                },
            )
        ]
        dependency_refs = [
            "kubernetes_namespace.default",
            "helm_release.my_operator",
        ]
        content = provider.render_template(
            "kubernetes/manifests.tf.j2",
            {"manifests": manifests, "dependency_refs": dependency_refs},
        )
        assert "depends_on" in content
        assert "helm_release.my_operator" in content
        assert "kubernetes_namespace.default" in content


class TestDependencyRefs:
    """Tests for dependency_refs (depends_on) rendering across all templates."""

    def test_secrets_renders_depends_on_with_refs(self, provider: KubernetesProvider) -> None:
        """Test secrets template renders depends_on when dependency_refs present."""
        secrets = [
            ResourceConfig(
                name="my-secret",
                type="secrets",
                provider="kubernetes",
                config={"namespace": "default", "type": "Opaque", "data": {"k": "v"}},
            )
        ]
        content = provider.render_template(
            "kubernetes/secrets.tf.j2",
            {"secrets": secrets, "dependency_refs": ["kubernetes_namespace.my_ns"]},
        )
        assert "depends_on" in content
        assert "kubernetes_namespace.my_ns" in content

    def test_secrets_no_depends_on_when_empty(self, provider: KubernetesProvider) -> None:
        """Test secrets template omits depends_on when no refs and no config.depends_on."""
        secrets = [
            ResourceConfig(
                name="my-secret",
                type="secrets",
                provider="kubernetes",
                config={"namespace": "default", "type": "Opaque", "data": {"k": "v"}},
            )
        ]
        content = provider.render_template(
            "kubernetes/secrets.tf.j2",
            {"secrets": secrets, "dependency_refs": []},
        )
        assert "depends_on" not in content

    def test_configmaps_renders_depends_on(self, provider: KubernetesProvider) -> None:
        """Test configmaps template renders depends_on when dependency_refs present."""
        configmaps = [
            ResourceConfig(
                name="my-config",
                type="configmaps",
                provider="kubernetes",
                config={"name": "my-config", "namespace": "default", "data": {"k": "v"}},
            )
        ]
        content = provider.render_template(
            "kubernetes/configmaps.tf.j2",
            {
                "configmaps": configmaps,
                "dependency_refs": ["kubernetes_namespace.my_ns"],
            },
        )
        assert "depends_on" in content
        assert "kubernetes_namespace.my_ns" in content

    def test_pvc_renders_depends_on(self, provider: KubernetesProvider) -> None:
        """Test PVC template renders depends_on when dependency_refs present."""
        pvcs = [
            ResourceConfig(
                name="data-pvc",
                type="persistentvolumeclaims",
                provider="kubernetes",
                config={"storage": "5Gi", "access_modes": ["ReadWriteOnce"]},
            )
        ]
        content = provider.render_template(
            "kubernetes/pvc.tf.j2",
            {"pvcs": pvcs, "dependency_refs": ["kubernetes_namespace.my_ns"]},
        )
        assert "depends_on" in content
        assert "kubernetes_namespace.my_ns" in content

    def test_deployments_renders_depends_on(self, provider: KubernetesProvider) -> None:
        """Test deployments template renders depends_on when dependency_refs present."""
        deployments = [
            ResourceConfig(
                name="my-app",
                type="deployments",
                provider="kubernetes",
                config={
                    "name": "my-app",
                    "containers": [{"name": "app", "image": "nginx:latest"}],
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/deployments.tf.j2",
            {
                "deployments": deployments,
                "dependency_refs": [
                    "kubernetes_namespace.my_ns",
                    "kubernetes_secret.my_secret",
                ],
            },
        )
        assert "depends_on" in content
        assert "kubernetes_namespace.my_ns" in content
        assert "kubernetes_secret.my_secret" in content

    def test_services_renders_depends_on(self, provider: KubernetesProvider) -> None:
        """Test services template renders depends_on when dependency_refs present."""
        services = [
            ResourceConfig(
                name="my-svc",
                type="services",
                provider="kubernetes",
                config={
                    "name": "my-svc",
                    "ports": [{"port": 80, "targetPort": 80}],
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/services.tf.j2",
            {
                "services": services,
                "dependency_refs": ["kubernetes_deployment.my_app"],
            },
        )
        assert "depends_on" in content
        assert "kubernetes_deployment.my_app" in content

    def test_ingress_renders_depends_on(self, provider: KubernetesProvider) -> None:
        """Test ingress template renders depends_on when dependency_refs present."""
        ingresses = [
            ResourceConfig(
                name="my-ingress",
                type="ingresses",
                provider="kubernetes",
                config={
                    "rules": [
                        {
                            "host": "example.com",
                            "paths": [
                                {
                                    "path": "/",
                                    "backend": {
                                        "service": {
                                            "name": "svc",
                                            "port": {"number": 80},
                                        }
                                    },
                                }
                            ],
                        }
                    ],
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/ingress.tf.j2",
            {
                "ingresses": ingresses,
                "dependency_refs": ["kubernetes_service.my_svc"],
            },
        )
        assert "depends_on" in content
        assert "kubernetes_service.my_svc" in content

    def test_jobs_renders_depends_on(self, provider: KubernetesProvider) -> None:
        """Test jobs template renders depends_on when dependency_refs present."""
        jobs = [
            ResourceConfig(
                name="init-job",
                type="jobs",
                provider="kubernetes",
                config={
                    "containers": [{"name": "init", "image": "busybox"}],
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/jobs.tf.j2",
            {"jobs": jobs, "dependency_refs": ["kubernetes_namespace.my_ns"]},
        )
        assert "depends_on" in content
        assert "kubernetes_namespace.my_ns" in content

    def test_cronjobs_renders_depends_on(self, provider: KubernetesProvider) -> None:
        """Test cronjobs template renders depends_on when dependency_refs present."""
        cronjobs = [
            ResourceConfig(
                name="hourly-task",
                type="cronjobs",
                provider="kubernetes",
                config={
                    "schedule": "0 * * * *",
                    "containers": [{"name": "task", "image": "task:latest"}],
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/cronjobs.tf.j2",
            {"cronjobs": cronjobs, "dependency_refs": ["kubernetes_namespace.my_ns"]},
        )
        assert "depends_on" in content
        assert "kubernetes_namespace.my_ns" in content

    def test_helm_releases_renders_automatic_and_manual_depends_on(
        self, provider: KubernetesProvider
    ) -> None:
        """Test helm_releases merges automatic dependency_refs with config.depends_on."""
        releases = [
            ResourceConfig(
                name="my-chart",
                type="helm_releases",
                provider="kubernetes",
                config={
                    "chart": "my-chart",
                    "depends_on": ["kubernetes_secret.extra"],
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/helm_releases.tf.j2",
            {
                "helm_releases": releases,
                "dependency_refs": ["kubernetes_namespace.my_ns"],
            },
        )
        assert "depends_on" in content
        assert "kubernetes_namespace.my_ns" in content
        assert "kubernetes_secret.extra" in content

    def test_rbac_sa_renders_depends_on(self, provider: KubernetesProvider) -> None:
        """Test RBAC service account renders depends_on with refs."""
        content = provider.render_template(
            "kubernetes/rbac.tf.j2",
            {
                "serviceaccounts": [
                    ResourceConfig(
                        name="app-sa",
                        type="serviceaccounts",
                        provider="kubernetes",
                        config={"namespace": "default"},
                    )
                ],
                "roles": [],
                "rolebindings": [],
                "clusterroles": [],
                "clusterrolebindings": [],
                "sa_dependency_refs": ["kubernetes_namespace.my_ns"],
                "role_dependency_refs": [],
                "rolebinding_dependency_refs": [],
                "clusterrole_dependency_refs": [],
                "clusterrolebinding_dependency_refs": [],
            },
        )
        assert "depends_on" in content
        assert "kubernetes_namespace.my_ns" in content

    def test_rbac_rolebinding_renders_depends_on(self, provider: KubernetesProvider) -> None:
        """Test RBAC role binding renders depends_on with refs."""
        content = provider.render_template(
            "kubernetes/rbac.tf.j2",
            {
                "serviceaccounts": [],
                "roles": [],
                "rolebindings": [
                    ResourceConfig(
                        name="binding",
                        type="rolebindings",
                        provider="kubernetes",
                        config={
                            "namespace": "default",
                            "role_ref": {"kind": "Role", "name": "my-role"},
                            "subjects": [{"kind": "ServiceAccount", "name": "my-sa"}],
                        },
                    )
                ],
                "clusterroles": [],
                "clusterrolebindings": [],
                "sa_dependency_refs": [],
                "role_dependency_refs": [],
                "rolebinding_dependency_refs": [
                    "kubernetes_namespace.my_ns",
                    "kubernetes_role.my_role",
                    "kubernetes_service_account.my_sa",
                ],
                "clusterrole_dependency_refs": [],
                "clusterrolebinding_dependency_refs": [],
            },
        )
        assert "depends_on" in content
        assert "kubernetes_namespace.my_ns" in content
        assert "kubernetes_role.my_role" in content
        assert "kubernetes_service_account.my_sa" in content

    def test_manifest_merges_automatic_and_manual_depends_on(
        self, provider: KubernetesProvider
    ) -> None:
        """Test manifests template merges dependency_refs with config.depends_on."""
        manifests = [
            ResourceConfig(
                name="my-crd",
                type="manifests",
                provider="kubernetes",
                config={
                    "manifest": {
                        "apiVersion": "example.com/v1",
                        "kind": "Custom",
                        "metadata": {"name": "my-crd"},
                        "spec": {},
                    },
                    "depends_on": ["kubernetes_secret.extra"],
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/manifests.tf.j2",
            {
                "manifests": manifests,
                "dependency_refs": ["helm_release.my_operator"],
            },
        )
        assert "depends_on" in content
        assert "helm_release.my_operator" in content
        assert "kubernetes_secret.extra" in content

    def test_no_depends_on_when_all_empty(self, provider: KubernetesProvider) -> None:
        """Test that no depends_on block is rendered when refs and config are empty."""
        deployments = [
            ResourceConfig(
                name="simple-app",
                type="deployments",
                provider="kubernetes",
                config={
                    "name": "simple-app",
                    "containers": [{"name": "app", "image": "nginx"}],
                },
            )
        ]
        content = provider.render_template(
            "kubernetes/deployments.tf.j2",
            {"deployments": deployments, "dependency_refs": []},
        )
        assert "depends_on" not in content


def test_restore_block_does_not_change_the_cronjob_terraform_1749(
    provider: KubernetesProvider,
) -> None:
    """The ``restore:`` block is read by the restore command only (#1749)."""
    base = {
        "schedule": "0 * * * *",
        "containers": [{"name": "task", "image": "task:latest"}],
    }
    plain = ResourceConfig(name="b", type="cronjobs", provider="kubernetes", config=dict(base))
    with_restore = ResourceConfig(
        name="b",
        type="cronjobs",
        provider="kubernetes",
        config={**base, "restore": {"claim": "data", "target": "/data", "tags": ["x"]}},
    )

    def render(resource: ResourceConfig) -> str:
        return provider.render_template(
            "kubernetes/cronjobs.tf.j2", {"cronjobs": [resource], "dependency_refs": []}
        )

    assert render(plain) == render(with_restore)


NASTY_VALUES: list[str] = [
    'say "hi"',
    "back\\slash \\n not a newline",
    "line1\nline2",
    "run ${HOME} and ${var.x} and %{if x}y%{endif}",
    "EOT",
    "a\nEOT\nb",
    "\u00fcber \U0001f600",
    "tab\there \x08\x0c",
    "$${already} %%{x}",
    "  indented\n  all lines",
    "",
]

needs_terraform = pytest.mark.skipif(
    shutil.which("terraform") is None, reason="terraform binary is not installed"
)


def _terraform(workdir: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run the local terraform binary offline in ``workdir`` (no provider, no network)."""
    terraform = shutil.which("terraform")
    assert terraform is not None
    env = {**os.environ, "TF_IN_AUTOMATION": "1", "HOME": str(workdir)}
    return subprocess.run(
        [terraform, *args, "-no-color"] if args[0] != "output" else [terraform, *args],
        cwd=workdir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _terraform_outputs(tmp_path: Path, name: str, hcl: str) -> dict[str, Any]:
    """Evaluate the ``output`` blocks of ``hcl`` with terraform and return their values."""
    workdir = tmp_path / name
    workdir.mkdir()
    (workdir / "main.tf").write_text(hcl, encoding="utf-8")
    for args in (("init", "-input=false"), ("apply", "-auto-approve", "-input=false")):
        done = _terraform(workdir, *args)
        assert done.returncode == 0, done.stdout + done.stderr
    out = _terraform(workdir, "output", "-json", "-no-color")
    return {k: v["value"] for k, v in json.loads(out.stdout).items()}


def _block(text: str, opener: str) -> str:
    """Return the ``{...}`` map that follows the first ``opener`` as an HCL value."""
    start = text.index(opener) + len(opener) - 1
    depth = 0
    for i in range(start, len(text)):
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        if depth == 0:
            return text[start : i + 1]
    raise AssertionError(f"unbalanced block after {opener!r}")


class TestHclEscaping2045:
    """Values from YAML reach Terraform as written, whatever they contain (#2045)."""

    def test_plain_values_render_unchanged(self, provider: KubernetesProvider) -> None:
        """A plain value renders the same text as it did before escaping."""
        content = provider.render_template(
            "kubernetes/namespaces.tf.j2",
            {
                "namespaces": [
                    ResourceConfig(
                        name="web",
                        type="namespaces",
                        provider="kubernetes",
                        config={"name": "web-app", "labels": {"app.kubernetes.io/name": "web"}},
                    )
                ]
            },
        )
        assert 'resource "kubernetes_namespace" "web_app" {' in content
        assert 'name = "web-app"' in content
        assert '"app.kubernetes.io/name" = "web"' in content

    def test_secret_references_stay_terraform_references(
        self, provider: KubernetesProvider
    ) -> None:
        """``var.`` references for secrets and ``depends_on`` entries are not quoted."""
        content = provider.render_template(
            "kubernetes/secrets.tf.j2",
            {
                "secrets": [
                    ResourceConfig(
                        name="db",
                        type="secrets",
                        provider="kubernetes",
                        config={
                            "name": "db",
                            "string_data_secrets": {"password": "db.password"},
                            "depends_on": ["kubernetes_namespace.web"],
                        },
                    )
                ],
                "dependency_refs": ["kubernetes_namespace.other"],
            },
        )
        assert re.search(r'"password" = var\.\w+\n', content)
        assert "kubernetes_namespace.web," in content
        assert "kubernetes_namespace.other," in content

    @needs_terraform
    def test_configmap_data_reaches_terraform_as_written(
        self, provider: KubernetesProvider, tmp_path: Path
    ) -> None:
        """Every ConfigMap value evaluates to the YAML text plus the one newline it always had."""
        data = {f"key{i}": v for i, v in enumerate(NASTY_VALUES)}
        data['we"ird\\key${x}'] = "v"
        content = provider.render_template(
            "kubernetes/configmaps.tf.j2",
            {
                "configmaps": [
                    ResourceConfig(
                        name="cm",
                        type="configmaps",
                        provider="kubernetes",
                        config={"name": "cm", "data": data},
                    )
                ],
                "dependency_refs": [],
            },
        )
        block = _block(content, "data = {")
        out = _terraform_outputs(tmp_path, "cm", f'output "data" {{\n  value = {block}\n}}\n')
        assert out["data"] == {k: v + "\n" for k, v in data.items()}

    @needs_terraform
    def test_labels_env_and_args_reach_terraform_as_written(
        self, provider: KubernetesProvider, tmp_path: Path
    ) -> None:
        """Labels, annotations, env values, commands and args keep quotes, ``${`` and newlines."""
        nasty = NASTY_VALUES
        labels = {f"l{i}": v for i, v in enumerate(nasty)}
        content = provider.render_template(
            "kubernetes/cronjobs.tf.j2",
            {
                "cronjobs": [
                    ResourceConfig(
                        name="job",
                        type="cronjobs",
                        provider="kubernetes",
                        config={
                            "name": "job",
                            "schedule": '*/5 * * * * "x" ${y}',
                            "labels": labels,
                            "annotations": dict(labels),
                            "containers": [
                                {
                                    "name": "c",
                                    "image": "example.com/img:1",
                                    "command": nasty,
                                    "args": nasty,
                                    "env": [{"name": "E", "value": v} for v in nasty],
                                }
                            ],
                        },
                    )
                ],
                "dependency_refs": [],
            },
        )
        meta = content[content.index("metadata {") :]
        env_values = re.findall(r"^\s+value = (.*)$", content, re.MULTILINE)
        command = re.search(r"command = (\[.*\])$", content, re.MULTILINE)
        args = re.search(r"^\s+args = (\[.*\])$", content, re.MULTILINE)
        schedule = re.search(r"schedule = (.*)$", content, re.MULTILINE)
        assert command and args and schedule
        out = _terraform_outputs(
            tmp_path,
            "cron",
            "\n".join(
                [
                    f'output "labels" {{ value = {_block(meta, "labels = {")} }}',
                    f'output "annotations" {{ value = {_block(meta, "annotations = {")} }}',
                    f'output "command" {{ value = {command.group(1)} }}',
                    f'output "args" {{ value = {args.group(1)} }}',
                    f'output "schedule" {{ value = {schedule.group(1)} }}',
                    f'output "env" {{ value = [{", ".join(env_values)}] }}',
                ]
            ),
        )
        assert out["labels"] == labels
        assert out["annotations"] == labels
        assert out["command"] == nasty
        assert out["args"] == nasty
        assert out["env"] == nasty
        assert out["schedule"] == '*/5 * * * * "x" ${y}'

    @needs_terraform
    def test_helm_values_and_manifest_spec_reach_terraform_as_written(
        self, provider: KubernetesProvider, tmp_path: Path
    ) -> None:
        """``values`` and a manifest ``spec`` keep ``${`` and a line ``EOT``."""
        values = {"script": "echo ${HOME}\nEOT\n%{if x}", "quote": 'a"b'}
        helm = provider.render_template(
            "kubernetes/helm_releases.tf.j2",
            {
                "helm_releases": [
                    ResourceConfig(
                        name="rel",
                        type="helm_releases",
                        provider="kubernetes",
                        config={
                            "chart": "c",
                            "values": values,
                            "set": [{"name": "a", "value": "${x}"}],
                        },
                    )
                ],
                "dependency_refs": [],
            },
        )
        manifest = provider.render_template(
            "kubernetes/manifests.tf.j2",
            {
                "manifests": [
                    ResourceConfig(
                        name="m",
                        type="manifests",
                        provider="kubernetes",
                        config={
                            "manifest": {
                                "apiVersion": "v1",
                                "kind": "Thing",
                                "metadata": {"name": "m", "labels": {"a": "${b}"}},
                                "spec": values,
                            }
                        },
                    )
                ],
                "dependency_refs": [],
            },
        )
        helm_values = re.search(r"values = \[(.*)\]$", helm, re.MULTILINE)
        spec = re.search(r'"spec" = (yamldecode\(.*\))$', manifest, re.MULTILINE)
        set_value = re.search(r'^\s+value = (".*")$', helm, re.MULTILINE)
        assert helm_values and spec and set_value
        out = _terraform_outputs(
            tmp_path,
            "helm",
            "\n".join(
                [
                    f'output "values" {{ value = yamldecode({helm_values.group(1)}) }}',
                    f'output "spec" {{ value = {spec.group(1)} }}',
                    f'output "set" {{ value = {set_value.group(1)} }}',
                    f'output "labels" {{ value = {_block(manifest, '"labels" = {')} }}',
                ]
            ),
        )
        assert out["values"] == values
        assert out["spec"] == values
        assert out["set"] == "${x}"
        assert out["labels"] == {"a": "${b}"}

    @needs_terraform
    def test_ingress_with_hostile_values_is_valid_hcl(
        self, provider: KubernetesProvider, tmp_path: Path
    ) -> None:
        """Quotes, backslashes and newlines in hosts, paths and names still parse."""
        bad = 'a"b\\c\nd${e}'
        rendered = provider.render_template(
            "kubernetes/ingress.tf.j2",
            {
                "ingresses": [
                    ResourceConfig(
                        name="ing",
                        type="ingresses",
                        provider="kubernetes",
                        config={
                            "name": "ing",
                            "annotations": {bad: bad},
                            "rules": [
                                {
                                    "host": bad,
                                    "paths": [
                                        {
                                            "path": bad,
                                            "backend": {
                                                "service": {"name": bad, "port": {"name": bad}}
                                            },
                                        }
                                    ],
                                }
                            ],
                        },
                    )
                ],
                "dependency_refs": [],
            },
        )
        workdir = tmp_path / "fmt"
        workdir.mkdir()
        (workdir / "main.tf").write_text(rendered, encoding="utf-8")
        done = _terraform(workdir, "fmt", "-list=false", "-write=false")
        assert done.returncode == 0, done.stderr
