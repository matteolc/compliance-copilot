import { useState } from "react";

export function Reviews() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--reviews">
      <h2>Reviews</h2>
      <input
        aria-label="Search reviews"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/reviews/new">Add reviews</a>
    </section>
  );
}
