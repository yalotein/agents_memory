import { RunningStatus, RunningStatusOld } from '@/constants/knowledge';

const runningStatusLabels: Record<string, { label: string; color: string }> = {
  [RunningStatus.UNSTART]: {
    label: 'UNSTART',
    color: 'rgba(var(--accent-primary))',
  },
  [RunningStatus.RUNNING]: {
    label: 'Parsing',
    color: 'var(--team-member)',
  },
  [RunningStatus.CANCEL]: {
    label: 'CANCEL',
    color: 'rgba(var(--state-warning))',
  },
  [RunningStatus.DONE]: {
    label: 'SUCCESS',
    color: 'rgba(var(--state-success))',
  },
  [RunningStatus.FAIL]: { label: 'FAIL', color: 'rgba(var(--state-error))' },
  [RunningStatus.SCHEDULE]: {
    label: 'Parsing',
    color: 'var(--team-member)',
  },
  [RunningStatus.QUEUED]: {
    label: 'Queued',
    color: 'rgba(var(--accent-primary))',
  },
  [RunningStatusOld.UNSTART]: {
    label: 'UNSTART',
    color: 'rgba(var(--accent-primary))',
  },
  [RunningStatusOld.RUNNING]: {
    label: 'Parsing',
    color: 'var(--team-member)',
  },
  [RunningStatusOld.CANCEL]: {
    label: 'CANCEL',
    color: 'rgba(var(--state-warning))',
  },
  [RunningStatusOld.DONE]: {
    label: 'SUCCESS',
    color: 'rgba(var(--state-success))',
  },
  [RunningStatusOld.FAIL]: {
    label: 'FAIL',
    color: 'rgba(var(--state-error))',
  },
  [RunningStatusOld.SCHEDULE]: {
    label: 'Parsing',
    color: 'var(--team-member)',
  },
};

export const RunningStatusMap = runningStatusLabels;

export * from '@/constants/knowledge';
