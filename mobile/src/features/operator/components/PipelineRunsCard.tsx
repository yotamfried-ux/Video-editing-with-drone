import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Pressable, View, StyleSheet } from 'react-native';
import { openExternalUrl } from '@/shared/lib/browserActions';
import { Card } from '@/shared/components/Card';
import { Text } from '@/shared/components/Text';
import { operatorFetch } from '@/features/operator/lib/operatorApi';
import type { PipelineRun, PipelineRunsResponse } from '@/features/operator/types/contracts';
import { Colors, Radius, Spacing } from '@/shared/constants/theme';

const COLLAPSED_LIMIT = 3;

const STATUS_LABEL: Record<string, string> = {
  queued: 'Queued',
  running: 'Running',
  succeeded: 'Succeeded',
  failed: 'Failed',
  no_input: 'No input',
  no_reviewable_drafts: 'No reviewable drafts',
  dispatch_failed: 'Dispatch failed',
};

const SOURCE_LABEL: Record<string, string> = {
  manual: 'Manual',
  upload: 'Upload',
  reset: 'Reset',
  reprocess: 'Re-edit',
  drive_watcher: 'Drive',
};

function fmtTime(value: string | null | undefined): string {
  if (!value) return '';
  return new Date(value).toLocaleString(undefined, {
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function fmtProgress(value: number | null | undefined): string {
  if (value == null) return '';
  return `${Math.round(value * 100)}%`;
}

function statusColor(status: string): string {
  if (status === 'succeeded') return Colors.success;
  if (status === 'failed' || status === 'dispatch_failed') return Colors.danger;
  if (status === 'queued' || status === 'running') return Colors.accent;
  return Colors.textSecondary;
}

function compactStage(run: PipelineRun): string {
  const stage = run.stage ? run.stage.replace(/_/g, ' ') : 'unknown';
  const progress = fmtProgress(run.progress);
  return progress ? `${stage} · ${progress}` : stage;
}

function modeLabel(run: PipelineRun): string | null {
  const mode = run.meta && typeof run.meta === 'object' ? (run.meta as Record<string, unknown>).mode : null;
  if (mode === 'reset_and_rerun') return 'Reset & rerun';
  if (mode === 'simple_raw') return 'RAW run';
  return null;
}

interface LeftOutRide { video: string; start: number | null; end: number | null; reason: string }

const LEFT_OUT_REASON: Record<string, string> = {
  no_ride_established: 'no ride was seen up close',
  primary_actor_not_told_apart: 'the surfer could not be told apart from others',
};

function leftOutRides(run: PipelineRun): LeftOutRide[] {
  const rides = (run.meta as Record<string, unknown> | null | undefined)?.left_out_rides;
  return Array.isArray(rides) ? (rides as LeftOutRide[]) : [];
}

function fmtSeconds(value: number | null): string {
  if (value == null) return '?';
  return `${Math.floor(value / 60)}:${String(Math.floor(value % 60)).padStart(2, '0')}`;
}

export function PipelineRunsCard({ onSelectRun, selectedRunId, refreshKey = 0, highlightRunId = null }: {
  onSelectRun?: (run: PipelineRun) => void;
  selectedRunId?: string | null;
  // Bump to reload immediately (e.g. right after the operator dispatches a run).
  refreshKey?: number;
  highlightRunId?: string | null;
}) {
  const [runs, setRuns] = useState<PipelineRun[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [expandedErrorId, setExpandedErrorId] = useState<string | null>(null);

  const loadRuns = useCallback(async () => {
    try {
      const result = await operatorFetch<PipelineRunsResponse>('/api/operator/pipeline/runs?limit=12');
      setRuns(result.runs ?? []);
      setError(null);
    } catch (e) {
      setRuns([]);
      setError(e instanceof Error ? e.message : 'Could not load pipeline runs');
    }
  }, []);

  useEffect(() => {
    loadRuns();
    const timer = setInterval(loadRuns, 10000);
    return () => clearInterval(timer);
  }, [loadRuns, refreshKey]);

  const visibleRuns = useMemo(
    () => (showAll ? runs : runs.slice(0, COLLAPSED_LIMIT)),
    [runs, showAll],
  );

  const hiddenCount = Math.max(0, runs.length - COLLAPSED_LIMIT);

  return (
    <Card bordered style={{ gap: Spacing.sm }}>
      <View style={styles.cardHeader}>
        <View style={{ flex: 1 }}>
          <Text variant="title">Recent pipeline runs</Text>
          {runs.length > 0 && (
            <Text variant="caption" color={Colors.textSecondary}>
              Showing {visibleRuns.length} of {runs.length}
            </Text>
          )}
        </View>
        {hiddenCount > 0 && (
          <Pressable onPress={() => setShowAll((value) => !value)} hitSlop={8}>
            <Text variant="caption" color={Colors.accent}>
              {showAll ? 'Show less' : `View all (${runs.length})`}
            </Text>
          </Pressable>
        )}
      </View>

      {error ? (
        <Text variant="caption" color={Colors.danger}>{error}</Text>
      ) : runs.length === 0 ? (
        <Text variant="caption" color={Colors.textSecondary}>No tracked runs yet.</Text>
      ) : (
        visibleRuns.map((run) => {
          const isErrorExpanded = expandedErrorId === run.id;
          const hasError = Boolean(run.error);
          return (
            <View key={run.id} style={[styles.runRow, highlightRunId === run.id && styles.runRowHighlight]} testID={`pipeline-run-${run.id}`}>
              <View style={styles.runTopLine}>
                <View style={[styles.statusDot, { backgroundColor: statusColor(run.status) }]} />
                <Text variant="caption" color={statusColor(run.status)} style={styles.statusText} numberOfLines={1}>
                  {STATUS_LABEL[run.status] ?? run.status}
                </Text>
                <Text variant="caption" color={Colors.textPrimary} style={styles.sourceText} numberOfLines={1}>
                  {modeLabel(run) ?? SOURCE_LABEL[run.source] ?? run.source} · {run.id.slice(0, 8)}
                </Text>
              </View>

              <Text variant="caption" color={Colors.textSecondary} numberOfLines={1}>
                {compactStage(run)} · {fmtTime(run.queued_at)}
              </Text>

              {/^https:\/\/github\.com\//.test(run.github_run_url ?? '') && (
                <Pressable onPress={() => { void openExternalUrl(run.github_run_url as string); }} accessibilityRole="link" hitSlop={8}>
                  <Text variant="caption" color={Colors.accent}>
                    {/\/actions\/runs\/\d+/.test(run.github_run_url as string) ? 'Open GitHub run' : 'Open GitHub workflow'}
                  </Text>
                </Pressable>
              )}
              {onSelectRun && (
                <Pressable onPress={() => onSelectRun(run)} accessibilityRole="button">
                  <Text variant="caption" color={selectedRunId === run.id ? Colors.accent : Colors.textSecondary}>
                    {selectedRunId === run.id ? 'Selected for reset' : 'Select this run for reset'}
                  </Text>
                </Pressable>
              )}
              {leftOutRides(run).length > 0 && (
                <View testID={`pipeline-run-left-out-${run.id}`}>
                  <Text variant="caption" color={Colors.textPrimary}>Not in any reel. Check in the recording:</Text>
                  {leftOutRides(run).map((ride) => (
                    <Text key={`${ride.video}-${ride.start}`} variant="caption" color={Colors.textSecondary}>
                      {ride.video}, {fmtSeconds(ride.start)}–{fmtSeconds(ride.end)}: {LEFT_OUT_REASON[ride.reason] ?? ride.reason}
                    </Text>
                  ))}
                </View>
              )}
              {hasError && (
                <Pressable
                  style={styles.errorToggle}
                  onPress={() => setExpandedErrorId(isErrorExpanded ? null : run.id)}
                >
                  <Text variant="caption" color={Colors.danger} numberOfLines={isErrorExpanded ? undefined : 1}>
                    {isErrorExpanded ? run.error : 'View error'}
                  </Text>
                </Pressable>
              )}
            </View>
          );
        })
      )}
    </Card>
  );
}

const styles = StyleSheet.create({
  cardHeader: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: Spacing.sm,
  },
  runRowHighlight: {
    backgroundColor: Colors.card,
  },
  runRow: {
    gap: 2,
    paddingVertical: Spacing.sm,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: Colors.cardBorder,
  },
  runTopLine: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: Spacing.xs,
  },
  statusDot: {
    width: 8,
    height: 8,
    borderRadius: Radius.full,
  },
  statusText: {
    minWidth: 76,
  },
  sourceText: {
    flex: 1,
  },
  errorToggle: {
    alignSelf: 'flex-start',
    marginTop: 2,
  },
});
