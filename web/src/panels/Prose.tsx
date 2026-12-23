/** A description as people write it for dbt, with the names it puts between backticks set apart by their ink. */
export const Prose = ({ text }: { text: string }) =>
  text.split(/`([^`]*)`/).map((part, i) => (i % 2 ? <em key={i}>{part}</em> : part));
