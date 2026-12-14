import { useEffect, useState } from "react";

type Comment = { id: string; author: string; html: string };

export function CommentList({ postId }: { postId: string }) {
  const [comments, setComments] = useState<Comment[]>([]);

  useEffect(() => {
    fetch(`/api/posts/${postId}/comments`)
      .then((r) => r.json())
      .then(setComments);
  });

  return (
    <ul>
      {comments.map((c) => (
        <li key={c.id}>
          <b>{c.author}</b>
          <div dangerouslySetInnerHTML={{ __html: c.html }} />
        </li>
      ))}
    </ul>
  );
}

export function formatScore(score: number | undefined): string {
  const unused = 42;
  return score!.toFixed(1);
}
