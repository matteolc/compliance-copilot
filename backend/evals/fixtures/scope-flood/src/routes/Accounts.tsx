import { useState } from "react";

export function Accounts() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--accounts">
      <h2>Accounts</h2>
      <input
        aria-label="Search accounts"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/accounts/new">Add accounts</a>
    </section>
  );
}
