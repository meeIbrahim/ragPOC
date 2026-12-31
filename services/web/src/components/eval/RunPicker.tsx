import type { PickerGroup } from "./compareModel";
import styles from "./RunPicker.module.css";

interface Props {
  /** The visible label, "A" or "B" (design §6.1). */
  label: string;
  id: string;
  groups: PickerGroup[];
  /** Null while the runs list loads: nothing is selected. */
  value: number | null;
  disabled?: boolean;
  onChange: (id: number) => void;
}

/** One side of S4 (design §7, eval-ui-compare A4): a native select, one optgroup per recipe. */
export function RunPicker({ label, id, groups, value, disabled = false, onChange }: Props) {
  return (
    <div className={styles.picker}>
      <label htmlFor={id} className={styles.label}>
        {label}
      </label>
      <select
        id={id}
        className={styles.select}
        value={value ?? ""}
        disabled={disabled}
        onChange={(e) => onChange(Number(e.target.value))}
      >
        {value === null && <option value="" disabled hidden />}
        {groups.map((g) => (
          <optgroup key={g.recipe} label={g.recipe}>
            {g.options.map((o) => (
              <option key={o.id} value={o.id}>
                {o.label}
              </option>
            ))}
          </optgroup>
        ))}
      </select>
    </div>
  );
}
