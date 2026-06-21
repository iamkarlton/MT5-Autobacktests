import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useRef } from "react";
import {
  createTargetPreset,
  deleteTargetPreset,
  getUserPrefs,
  saveLastTargetSelection,
  type BatchTarget,
  type LastTargetSelection,
  type TargetPreset,
} from "../api";
import { queryKeys } from "../queryKeys";

const SAVE_DEBOUNCE_MS = 500;

export function useTargetPresets(ea: string) {
  const qc = useQueryClient();
  const saveTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const prefsQuery = useQuery({
    queryKey: queryKeys.userPrefs,
    queryFn: getUserPrefs,
    staleTime: 30_000,
  });

  const presets = useMemo(() => {
    const all = prefsQuery.data?.target_presets ?? [];
    if (!ea) return all.filter((p) => !p.ea);
    return all.filter((p) => !p.ea || p.ea === ea);
  }, [prefsQuery.data, ea]);

  const lastSelection = useMemo((): LastTargetSelection | undefined => {
    if (!ea) return undefined;
    return prefsQuery.data?.last_target_selection?.[ea];
  }, [prefsQuery.data, ea]);

  const invalidate = useCallback(() => {
    void qc.invalidateQueries({ queryKey: queryKeys.userPrefs });
  }, [qc]);

  const savePresetMutation = useMutation({
    mutationFn: (body: { name: string; targets: BatchTarget[]; ea?: string | null }) =>
      createTargetPreset(body),
    onSuccess: invalidate,
  });

  const deletePresetMutation = useMutation({
    mutationFn: (presetId: string) => deleteTargetPreset(presetId),
    onSuccess: invalidate,
  });

  const savePreset = useCallback(
    (name: string, targets: BatchTarget[]) => {
      if (!name.trim() || targets.length === 0) return;
      savePresetMutation.mutate({ name: name.trim(), targets, ea: ea || null });
    },
    [ea, savePresetMutation],
  );

  const deletePreset = useCallback(
    (presetId: string) => {
      deletePresetMutation.mutate(presetId);
    },
    [deletePresetMutation],
  );

  const scheduleLastSelectionSave = useCallback(
    (selection: LastTargetSelection) => {
      if (!ea) return;
      if (saveTimer.current) clearTimeout(saveTimer.current);
      saveTimer.current = setTimeout(() => {
        void saveLastTargetSelection(ea, selection).then(() => {
          void qc.invalidateQueries({ queryKey: queryKeys.userPrefs });
        });
      }, SAVE_DEBOUNCE_MS);
    },
    [ea, qc],
  );

  return {
    prefsLoading: prefsQuery.isLoading,
    presets,
    lastSelection,
    savePreset,
    deletePreset,
    scheduleLastSelectionSave,
    isSavingPreset: savePresetMutation.isPending,
    isDeletingPreset: deletePresetMutation.isPending,
  };
}

export type { TargetPreset };
