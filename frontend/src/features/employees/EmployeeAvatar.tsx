import { useEffect, useState } from "react";
import { useAuth } from "../auth/AuthContext";

export function EmployeeAvatar({
  name,
  photoUrl,
  className = "",
}: {
  name: string;
  photoUrl: string | null;
  className?: string;
}) {
  const { apiFileRequest } = useAuth();
  const [imageUrl, setImageUrl] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    let objectUrl: string | null = null;
    setImageUrl(null);
    if (photoUrl) {
      void apiFileRequest(photoUrl)
        .then((blob) => {
          if (!active) return;
          objectUrl = URL.createObjectURL(blob);
          setImageUrl(objectUrl);
        })
        .catch(() => {
          if (active) setImageUrl(null);
        });
    }
    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [apiFileRequest, photoUrl]);

  const initials = name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? "")
    .join("");

  return (
    <span className={`employee-avatar ${className}`} aria-label={name}>
      {imageUrl ? <img src={imageUrl} alt="" /> : <span aria-hidden="true">{initials || "?"}</span>}
    </span>
  );
}
