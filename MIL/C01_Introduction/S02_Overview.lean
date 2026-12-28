module
public import MIL.Common

open Nat

-- Здесь у нас данные.
#check 2 + 2

def f (x : ℕ) :=
  x + 3

#check f

-- Здесь высказывания. Они имеют тип `Prop`.
#check 2 + 2 = 4

def FermatLastTheorem :=
  ∀ x y z n : ℕ, n > 2 ∧ x * y * z ≠ 0 → x ^ n + y ^ n ≠ z ^ n

#check FermatLastTheorem

-- Здесь доказательства высказываний.
theorem easy : 2 + 2 = 4 :=
  rfl

#check easy

theorem hard : FermatLastTheorem :=
  sorry

#check hard

-- Вот несколько доказательств.
example : ∀ m n : Nat, Even n → Even (m * n) := fun m n ⟨k, (hk : n = k + k)⟩ ↦
  have hmn : m * n = m * k + m * k := by rw [hk, mul_add]
  show ∃ l, m * n = l + l from ⟨_, hmn⟩

example : ∀ m n : Nat, Even n → Even (m * n) :=
fun m n ⟨k, hk⟩ ↦ ⟨m * k, by rw [hk, mul_add]⟩

example : ∀ m n : Nat, Even n → Even (m * n) := by
  -- Пусть m и n — натуральные числа и n = k + k.
  rintro m n ⟨k, hk⟩
  -- Нужно показать, что m * n вдвое больше некоторого числа. Возьмём m * k.
  use m * k
  -- Подставим выражение для n.
  rw [hk]
  -- Теперь равенство очевидно.
  ring

example : ∀ m n : Nat, Even n → Even (m * n) := by
  rintro m n ⟨k, hk⟩; use m * k; rw [hk]; ring

example : ∀ m n : Nat, Even n → Even (m * n) := by
  intros; simp [*, parity_simps]

