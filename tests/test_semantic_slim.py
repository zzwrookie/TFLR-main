from __future__ import annotations

import unittest

import numpy as np

from tflr_light.semantic_slim import (
    SemanticSketchSlim,
    exact_ip_token,
    netflow_nll_role,
    netflow_residual_text,
    port_bucket,
    scope_ip,
)


class SemanticSlimMappingTest(unittest.TestCase):
    def test_scope_ip_maps_ipv4_addresses(self) -> None:
        cases = {
            "127.0.0.1": "ip_loopback",
            "0.0.0.0": "ip_zero",
            "0.1.2.3": "ip_zero",
            "10.1.2.3": "ip_private",
            "192.168.1.20": "ip_private",
            "172.16.0.1": "ip_private",
            "172.31.255.255": "ip_private",
            "172.15.255.255": "ip_public",
            "172.32.0.1": "ip_public",
            "169.254.1.1": "ip_public",
            "100.64.0.1": "ip_public",
            "128.55.12.167": "ip_internal_env",
            "141.43.176.203": "ip_public",
            "": "ip_unknown",
            None: "ip_unknown",
            "not-an-ip": "ip_unknown",
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(scope_ip(value), expected)

    def test_port_bucket_maps_ports(self) -> None:
        cases = {
            None: "port_0",
            "": "port_0",
            "NA": "port_0",
            "abc": "port_0",
            "-1": "port_0",
            "0": "port_0",
            "1": "port_system",
            "80": "port_system",
            "1023": "port_system",
            "1024": "port_registered",
            "49151": "port_registered",
            "49152": "port_ephemeral",
            "65535": "port_ephemeral",
            "65536": "port_invalid",
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(port_bucket(value), expected)

    def test_netflow_nll_role_uses_scope_and_port_bucket(self) -> None:
        self.assertEqual(
            netflow_nll_role("128.55.12.167", "80"),
            "netflow|ip_internal_env|port_system",
        )

    def test_netflow_residual_text_uses_exact_ip_only(self) -> None:
        residual = netflow_residual_text("128.55.12.167")

        self.assertEqual(residual, "netflow ip_128_55_12_167")
        self.assertNotIn("port", residual)
        self.assertNotIn("ip_internal_env", residual)

    def test_exact_ip_token_normalizes_ipv4_and_rejects_invalid(self) -> None:
        self.assertEqual(exact_ip_token("128.055.012.167"), "ip_128_55_12_167")
        self.assertEqual(exact_ip_token(""), "ip_unknown")
        self.assertEqual(exact_ip_token(None), "ip_unknown")
        self.assertEqual(exact_ip_token("bad"), "ip_unknown")


class SemanticSketchSlimTest(unittest.TestCase):
    def test_encode_returns_fixed_finite_l2_normalized_vectors(self) -> None:
        sketch = SemanticSketchSlim(latent_dim=32, max_tokens=96)

        vector = sketch.encode("EVENT_WRITE", "file", "alpha beta")

        self.assertEqual(vector.shape, (32,))
        self.assertEqual(vector.dtype, np.float32)
        self.assertTrue(np.all(np.isfinite(vector)))
        self.assertAlmostEqual(float(np.linalg.norm(vector)), 1.0, places=6)

    def test_encode_text_only_empty_text_returns_zero_vector(self) -> None:
        sketch = SemanticSketchSlim(latent_dim=32, max_tokens=96)

        empty_text_vector = sketch.encode("EVENT_OPEN", "file", "")

        self.assertEqual(empty_text_vector.shape, (32,))
        self.assertTrue(np.all(np.isfinite(empty_text_vector)))
        self.assertAlmostEqual(float(np.linalg.norm(empty_text_vector)), 0.0, places=6)

    def test_encode_text_only_uses_natural_tokens_without_field_prefixes(self) -> None:
        sketch = SemanticSketchSlim(latent_dim=32, max_tokens=96)

        tokens = list(
            sketch.text_only_tokens(
                "process native_process system_server event_read process",
            ),
        )

        self.assertEqual(
            tokens,
            ["process", "native_process", "system_server", "event_read", "process"],
        )
        self.assertNotIn("action:event_read", tokens)
        self.assertNotIn("object_type:process", tokens)
        self.assertFalse(any(token.startswith("text:") for token in tokens))

    def test_encode_distinct_natural_tokens_change_direction(self) -> None:
        sketch = SemanticSketchSlim(latent_dim=32, max_tokens=96)

        single = sketch.encode_text("process native_process system_server read file")
        other = sketch.encode_text("process org_mozilla firefox read file")

        self.assertFalse(np.array_equal(single, other))


if __name__ == "__main__":
    unittest.main()
