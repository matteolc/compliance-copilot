import { useState } from "react";

export function Reports() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--reports">
      <h2>Reports</h2>
      <input
        aria-label="Search reports"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/reports/new">Add reports</a>
    </section>
  );
}
