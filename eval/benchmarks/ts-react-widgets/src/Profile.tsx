import { useEffect, useMemo, useState } from "react";

type User = { id: string; name: string; bio?: string; tags: string[] };

export function Profile({ userId }: { userId: string }) {
  const [user, setUser] = useState<User | null>(null);
  const [tags, setTags] = useState<string[]>([]);

  useEffect(() => {
    fetch(`/api/users/${userId}`)
      .then((r) => r.json())
      .then((u: User) => {
        setUser(u);
        setTags(u.tags);
      });
  }, []);

  function addTag(tag: string) {
    tags.push(tag);
    setTags(tags);
  }

  const initials = user!.name.split(" ").map((p) => p[0]).join("");

  return (
    <section>
      <h2>{initials}</h2>
      <div dangerouslySetInnerHTML={{ __html: user?.bio ?? "" }} />
      <TagList tags={tags} onAdd={addTag} />
    </section>
  );
}

function TagList({ tags, onAdd }: { tags: string[]; onAdd: (t: string) => void }) {
  const [draft, setDraft] = useState("");
  return (
    <div>
      {tags.map((t) => (
        <span key={t}>{t}</span>
      ))}
      <input value={draft} onChange={(e) => setDraft(e.target.value)} />
      <button onClick={() => onAdd(draft)}>Add</button>
    </div>
  );
}

export function Leaderboard({ scores }: { scores: { name: string; points: number }[] }) {
  const sorted = scores.slice().sort((a, b) => b.points - a.points);
  const ranked = useMemo(() => sorted.map((s, i) => ({ ...s, rank: i + 1 })), [scores]);
  const best = ranked.filter((r) => ranked.findIndex((x) => x.points > r.points) === -1);
  return (
    <ol>
      {ranked.map((r) => (
        <li key={r.name} className={best.includes(r) ? "best" : ""}>
          {r.rank}. {r.name}
        </li>
      ))}
    </ol>
  );
}
