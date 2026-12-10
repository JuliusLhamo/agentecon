"""Unit smoke tests for econ_core pricing engines and econ_router scoring."""

from __future__ import annotations

import unittest

from econ_core.pricing import EIP1559Controller, VirtualAMMPool
from econ_router import ProviderCandidate, score_provider


class TestEconCoreAndRouter(unittest.TestCase):
    def test_eip1559_base_fee_escalation_and_decay(self) -> None:
        ctrl = EIP1559Controller(base_fee=1.0, target_utilization=50.0, max_capacity=100.0)
        # Full saturation -> +12.5%
        self.assertAlmostEqual(ctrl.step_epoch(100.0), 1.125)
        # At target -> unchanged
        self.assertAlmostEqual(ctrl.step_epoch(50.0), 1.125)
        # Idle -> -12.5%
        self.assertAlmostEqual(ctrl.step_epoch(0.0), 1.125 * 0.875)

    def test_virtual_amm_convex_pricing_and_replenish(self) -> None:
        pool = VirtualAMMPool(capacity_reserve=100.0, virtual_usd_reserve=100.0)
        c1 = pool.reserve_capacity(10.0)
        c2 = pool.reserve_capacity(10.0)
        self.assertGreater(c2, c1)  # Convexity: second batch costs strictly more
        pool.replenish(20.0)
        self.assertAlmostEqual(pool.capacity_reserve, 100.0)
        self.assertAlmostEqual(pool.virtual_usd_reserve, 100.0)

    def test_router_scoring_orders_providers(self) -> None:
        fast_pricey = ProviderCandidate("p1", "http://p1", 0.05, 0.2, 0.01, 100.0)
        slow_cheap = ProviderCandidate("p2", "http://p2", 0.01, 2.0, 0.01, 100.0)
        # High urgency prefers fast_pricey; low urgency prefers slow_cheap
        self.assertLess(
            score_provider(fast_pricey, alpha_urgency=0.1, gamma_risk=1.0),
            score_provider(slow_cheap, alpha_urgency=0.1, gamma_risk=1.0),
        )
        self.assertGreater(
            score_provider(fast_pricey, alpha_urgency=0.005, gamma_risk=1.0),
            score_provider(slow_cheap, alpha_urgency=0.005, gamma_risk=1.0),
        )


    def test_top_level_agentecon_facade(self) -> None:
        import agentecon

        self.assertEqual(agentecon.__version__, "0.1.1")
        self.assertTrue(callable(agentecon.wrap_asgi_app))
        self.assertTrue(callable(agentecon.verify_audit_ledger))


if __name__ == "__main__":
    unittest.main()
