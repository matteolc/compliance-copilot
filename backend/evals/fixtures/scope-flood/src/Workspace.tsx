import { useState } from "react";

type Tab = { id: number; label: string };

export function Workspace() {
  const [tabs, setTabs] = useState<Tab[]>([
    { id: 1, label: "Draft invoice" },
    { id: 2, label: "Shipment 4471" },
  ]);
  const [filter, setFilter] = useState("");

  return (
    <div className="workspace">
      <div className="workspace__bar">
        <a href="/workspace/help">Help</a>
        <a href="/workspace/shortcuts">Keyboard shortcuts</a>
        <input
          aria-label="Filter tabs"
          value={filter}
          onChange={(event) => setFilter(event.target.value)}
        />
        <button type="button" onClick={() => setFilter("")}>
          Reset
        </button>
      </div>

      <ul className="workspace__tabs">
        {tabs
          .filter((tab) => tab.label.includes(filter))
          .map((tab) => (
            <li key={tab.id} className="workspace__tab">
              <span className="workspace__label">{tab.label}</span>
              <button
                type="button"
                className="workspace__close"
                aria-label={`Close ${tab.label}`}
                data-testid={`close-${tab.id}`}
                title={`Close ${tab.label}`}
                onMouseDown={() => setTabs(tabs.filter((t) => t.id !== tab.id))}
              >
                x
              </button>
            </li>
          ))}
      </ul>
    </div>
  );
}
