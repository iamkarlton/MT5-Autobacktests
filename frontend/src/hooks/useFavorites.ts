import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { getUserPrefs, setRunNote, toggleFavorite } from "../api";

export function useFavorites() {
  const qc = useQueryClient();
  const { data, isLoading } = useQuery({
    queryKey: ["user-prefs"],
    queryFn: getUserPrefs,
    staleTime: 30_000,
  });

  const toggle = useMutation({
    mutationFn: toggleFavorite,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["user-prefs"] });
      qc.invalidateQueries({ queryKey: ["tests-library"] });
    },
  });

  const saveNote = useMutation({
    mutationFn: ({ runId, note }: { runId: string; note: string }) => setRunNote(runId, note),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["user-prefs"] });
      qc.invalidateQueries({ queryKey: ["tests-library"] });
    },
  });

  const favorites = new Set(data?.favorites ?? []);

  return {
    favorites,
    notes: data?.notes ?? {},
    isLoading,
    isFavorite: (runId: string) => favorites.has(runId),
    toggleFavorite: (runId: string) => toggle.mutate(runId),
    togglePending: toggle.isPending,
    saveNote: (runId: string, note: string) => saveNote.mutate({ runId, note }),
  };
}
