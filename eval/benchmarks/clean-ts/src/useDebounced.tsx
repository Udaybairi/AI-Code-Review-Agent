import { useEffect, useState } from "react";

export function useDebounced<T>(value: T, delayMs: number): T {
  const [debounced, setDebounced] = useState(value);

  useEffect(() => {
    const id = setTimeout(() => setDebounced(value), delayMs);
    return () => clearTimeout(id);
  }, [value, delayMs]);

  return debounced;
}

type Props = { onSearch: (q: string) => void };

export function SearchBox({ onSearch }: Props) {
  const [query, setQuery] = useState("");
  const debounced = useDebounced(query, 300);

  useEffect(() => {
    if (debounced.trim().length > 0) {
      onSearch(debounced.trim());
    }
  }, [debounced, onSearch]);

  return (
    <label>
      Search
      <input value={query} onChange={(e) => setQuery(e.target.value)} />
    </label>
  );
}
