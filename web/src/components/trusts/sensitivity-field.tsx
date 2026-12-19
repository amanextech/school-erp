import { FormField, Select } from "@/design-system";

/** How an "other" identifier is shown to people who only view. Anything not marked public is hidden. */
export function SensitivityField({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  return (
    <FormField label="Who may see it" hint="It cannot be changed later: retire the identifier and record it again.">
      {(props) => (
        <Select {...props} value={value} onChange={(event) => onChange(event.target.value)}>
          <option value="SENSITIVE">Sensitive: hidden from people who only view</option>
          <option value="PUBLIC">Public: shown to everyone who can view this record</option>
        </Select>
      )}
    </FormField>
  );
}
