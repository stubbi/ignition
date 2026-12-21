/-
Ignition G1, version 1. Integer energy readings over one common interval,
in any consistent unit. Gross generation has lower bound gMin. Three
non-overlapping plant loads and an upper bound on the remaining error
are charged against that generation. The uncertainty box includes its
worst corner. No claim is made that any set of measurements fits the box.
-/
import Std
namespace Ignition

def GuaranteedExport (gMin heatingMax coolingMax otherMax errorMax : Int) : Prop :=
  ∀ gen heat cool other err : Int,
    gMin ≤ gen → heat ≤ heatingMax → cool ≤ coolingMax →
    other ≤ otherMax → err ≤ errorMax →
    0 < gen - heat - cool - other - err

theorem export_criterion (g h c o e : Int) :
    GuaranteedExport g h c o e ↔ h + c + o + e < g := by
  constructor
  · intro certificate
    have worst := certificate g h c o e (by omega) (by omega)
      (by omega) (by omega) (by omega)
    omega
  · intro margin gen heat cool other err hg hh hc ho he
    omega

theorem zero_margin_fails (h c o e : Int) :
    ¬ GuaranteedExport (h + c + o + e) h c o e := by
  rw [export_criterion]
  omega

#print axioms export_criterion
#print axioms zero_margin_fails
end Ignition
