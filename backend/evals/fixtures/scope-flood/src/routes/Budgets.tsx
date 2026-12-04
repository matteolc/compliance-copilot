import { useState } from "react";

export function Budgets() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--budgets">
      <h2>Budgets</h2>
      <input
        aria-label="Search budgets"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/budgets/new">Add budgets</a>
    </section>
  );
}
