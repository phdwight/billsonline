from __future__ import annotations

import math
from typing import Dict, List, Iterable

from pydantic import BaseModel, ConfigDict, computed_field

from ..models import MonthlyBill, MeterReading, Participant, BillComponent, ComponentAdjustment

# Canonical set of split methods accepted by BillCalculator. Routes and services
# must validate against this tuple rather than duplicating the literal list.
VALID_SPLIT_METHODS: tuple[str, ...] = ('usage', 'equal', 'percentage', 'amount')
DISTRIBUTION_SPLIT_METHODS: tuple[str, ...] = ('percentage', 'amount')


def _dist_value(dist: dict, pid: int) -> float:
    """Read a participant's value from a distribution map.

    JSON round-trips turn integer keys into strings, so both are accepted.
    Missing, negative, non-numeric and non-finite values count as 0.
    """
    raw = dist.get(str(pid), dist.get(pid, 0))
    try:
        val = float(raw or 0)
    except (TypeError, ValueError):
        return 0.0
    return val if math.isfinite(val) and val > 0 else 0.0


def compute_base_map(
    comp: BillComponent,
    participants: List[Participant],
    usage_by_pid: Dict[int, float],
) -> Dict[int, float]:
    """Unrounded share of one component per participant, before adjustments.

    This is the single definition of how each split method divides a bill;
    the calculator, the month view and redistribution validation all use it.

    usage:      proportional to each member's kWh. Only the given participants
                count toward the total, so a leftover reading of someone who is
                not a member of the month cannot dilute the members' shares.
    equal:      amount / number of participants (also the fallback for an
                unknown method).
    percentage: comp.distribution holds percents, normalized to their sum, so
                they need not add up to 100. With no percents entered the
                bill is split equally.
    amount:     comp.distribution holds fixed pesos. The component editor
                only saves shares that add up to comp.amount, but they can
                go stale afterwards (the bill total is edited, a member is
                unlinked). Stale shares are scaled to the bill total, and with
                no shares at all the bill is split equally, so a component is
                always charged in full.
    """
    if not participants:
        return {}
    amount = float(comp.amount or 0)
    method = comp.split_method
    dist = getattr(comp, 'distribution', None) or {}

    if method == 'usage':
        total_usage = sum(usage_by_pid.get(p.id, 0.0) for p in participants)
        if total_usage <= 0:
            return {p.id: 0.0 for p in participants}
        return {p.id: amount * (usage_by_pid.get(p.id, 0.0) / total_usage) for p in participants}
    if method == 'percentage':
        pcts = {p.id: _dist_value(dist, p.id) for p in participants}
        total_pct = sum(pcts.values())
        if total_pct <= 0:
            equal_share = amount / len(participants)
            return {p.id: equal_share for p in participants}
        return {pid: amount * (pct / total_pct) for pid, pct in pcts.items()}
    if method == 'amount':
        shares = {p.id: _dist_value(dist, p.id) for p in participants}
        total_shares = sum(shares.values())
        if total_shares <= 0:
            equal_share = amount / len(participants)
            return {p.id: equal_share for p in participants}
        return {pid: amount * (share / total_shares) for pid, share in shares.items()}
    equal_share = amount / len(participants)
    return {p.id: equal_share for p in participants}


class DynamicContribution(BaseModel):
    """Pydantic model for participant contribution data."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    participant: Participant
    components: Dict[str, float]

    @computed_field
    @property
    def total(self) -> float:
        return round(sum(self.components.values()), 2)


class BillCalculator:
    # ========================= Dynamic components API =========================

    # pylint: disable=too-many-arguments,too-many-branches
    def compute_contributions_dynamic(
        self,
        bill: MonthlyBill,
        components: List[BillComponent],
        readings: List[MeterReading],
        participants: List[Participant],
        component_adjustments: Iterable[ComponentAdjustment] | None = None,
    ) -> List[DynamicContribution]:
        """Compute contributions for arbitrary components.

        components: BillComponent objects with amount and split_method.
        component_adjustments: ComponentAdjustment entries per (component_id, participant_id)
            with zero flag and optional redis_rule.
        Returns list of DynamicContribution preserving per-component columns by name.
        """
        if not participants or not components:
            return [
                DynamicContribution(participant=p, components={})
                for p in participants
            ]

        usage_by_pid: Dict[int, float] = {r.participant_id: r.usage() for r in readings}

        adjs_by_comp: Dict[int, Dict[int, ComponentAdjustment]] = {}
        if component_adjustments:
            for adj in component_adjustments:
                adjs_by_comp.setdefault(adj.component_id, {})[adj.participant_id] = adj

        # Compute per-component amounts per participant
        per_comp_amounts: Dict[int, Dict[str, float]] = {p.id: {} for p in participants}

        for comp in sorted(components, key=lambda c: (c.position or 0, c.id)):
            base_map = compute_base_map(comp, participants, usage_by_pid)

            # Apply zero and redistribution for this component
            final_map = self._apply_component_adjustments_dynamic(
                component=comp,
                base_map=base_map,
                adjustments_for_component=adjs_by_comp.get(comp.id, {}),
            )

            # Round and store by component name
            for p in participants:
                per_comp_amounts[p.id][comp.name] = round(final_map.get(p.id, 0.0), 2)

        # Build DynamicContribution objects
        dyn_contribs: List[DynamicContribution] = []
        for p in participants:
            dyn_contribs.append(
                DynamicContribution(participant=p, components=per_comp_amounts.get(p.id, {}))
            )
        return dyn_contribs

    def _apply_component_adjustments_dynamic(
        self,
        component: BillComponent,
        base_map: Dict[int, float],
        adjustments_for_component: Dict[int, ComponentAdjustment],
    ) -> Dict[int, float]:
        """Return adjusted amounts per participant for one component. Preserves total after rounding.
        adjustments_for_component: map of participant_id -> ComponentAdjustment
        """
        # start with base amounts (unrounded for distribution math)
        amounts = dict(base_map)

        # Collect participants to redistribute (explicit zero or any rule implies zeroing own share)
        # Rows for people who are not in base_map (not members of the month)
        # are ignored: they must neither be zeroed nor become valid targets.
        zeros = {
            pid
            for pid, adj in adjustments_for_component.items()
            if pid in base_map and (getattr(adj, 'zero', False) or getattr(adj, 'redis_rule', None))
        }
        for pid in zeros:
            amounts[pid] = 0.0

        remaining_ids = [pid for pid, amt in amounts.items() if amt > 0]

        # Hand each zeroed share to its rule's targets. Whatever a rule does
        # not place (no rule, or no target is a member) stays "unplaced".
        unplaced: Dict[int, float] = {}
        for zpid in zeros:
            adj = adjustments_for_component.get(zpid)
            rule = getattr(adj, 'redis_rule', None) if adj else None
            to_distribute = base_map.get(zpid, 0.0)
            placed = 0.0
            if isinstance(rule, dict) and 'mode' in rule and 'targets' in rule:
                mode = rule.get('mode')
                targets = rule.get('targets') or {}
                if mode == 'percent':
                    placed = self._allocate_percent(to_distribute, targets, remaining_ids, amounts, source_pid=zpid)
                elif mode == 'amount':
                    placed = self._allocate_amount(to_distribute, targets, remaining_ids, amounts, source_pid=zpid)
            unplaced[zpid] = max(0.0, to_distribute - placed)

        leftover = sum(unplaced.values())
        if leftover > 0:
            if remaining_ids:
                # Split equally among the members still paying.
                self._distribute_leftover(leftover, 0.0, remaining_ids, amounts)
            else:
                # Nobody is left to take it: the share stays with its owner
                # rather than disappearing from the bill.
                for zpid, amt in unplaced.items():
                    amounts[zpid] += amt

        # Rounding correction: the rounded shares must add up to the rounded
        # total. Put any difference on the largest payer.
        rounded = {pid: round(val, 2) for pid, val in amounts.items()}
        target_total = round(sum(base_map.values()), 2)
        current_total = round(sum(rounded.values()), 2)
        cents = int(round((target_total - current_total) * 100))
        if cents:
            # Largest unrounded share first, one centavo each, so the
            # correction also works when every share rounds to zero.
            step = 0.01 if cents > 0 else -0.01
            order = sorted(amounts, key=lambda pid: (-amounts[pid], pid))
            order = [pid for pid in order if amounts[pid] > 0] or order
            remaining_cents = abs(cents)
            guard = 0
            while remaining_cents and order and guard < 10_000:
                for pid in order:
                    if not remaining_cents:
                        break
                    if step < 0 and rounded[pid] < 0.01:
                        continue
                    rounded[pid] = round(rounded[pid] + step, 2)
                    remaining_cents -= 1
                guard += 1

        return rounded

    # Contributions are handled exclusively via dynamic components.

    @staticmethod
    def _valid_targets(targets: Dict, amounts: Dict[int, float]) -> Dict[int, float]:
        """Targets that are members of the month, with positive finite weights."""
        valid: Dict[int, float] = {}
        for tpid, weight in (targets or {}).items():
            try:
                tpid_i = int(tpid)
                weight_f = float(weight)
            except (TypeError, ValueError):
                continue
            if tpid_i in amounts and math.isfinite(weight_f) and weight_f > 0:
                valid[tpid_i] = valid.get(tpid_i, 0.0) + weight_f
        return valid

    def _allocate_weighted(self, to_distribute: float, targets: Dict, amounts: Dict[int, float]) -> float:
        """Give all of `to_distribute` to the valid targets, in proportion to
        their weights. Returns the amount placed (0 when no target is valid)."""
        valid = self._valid_targets(targets, amounts)
        total = sum(valid.values())
        if total <= 0 or to_distribute <= 0:
            return 0.0
        for tpid, weight in valid.items():
            amounts[tpid] += to_distribute * (weight / total)
        return to_distribute

    def _allocate_percent(
        self,
        to_distribute: float,
        targets: Dict,
        remaining_ids: List[int],
        amounts: Dict[int, float],
        source_pid: int = None,
    ) -> float:
        """Percent rule: split the whole share by the targets' percentages."""
        return self._allocate_weighted(to_distribute, targets, amounts)

    def _allocate_amount(
        self,
        to_distribute: float,
        targets: Dict,
        remaining_ids: List[int],
        amounts: Dict[int, float],
        source_pid: int = None,
    ) -> float:
        """Amount rule: the saved pesos equal the share when the rule is
        saved. If the share changes later (bill total or readings edited),
        the rule keeps its proportions and still moves the whole share."""
        return self._allocate_weighted(to_distribute, targets, amounts)

    def _distribute_leftover(
        self,
        zeroed_total: float,
        allocated: float,
        remaining_ids: List[int],
        amounts: Dict[int, float]
    ) -> None:
        leftover = max(0.0, zeroed_total - allocated)
        if leftover > 0 and remaining_ids:
            equal_increment = leftover / len(remaining_ids)
            for pid in remaining_ids:
                amounts[pid] += equal_increment
