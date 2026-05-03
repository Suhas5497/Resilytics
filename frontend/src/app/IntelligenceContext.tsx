/* eslint-disable react-refresh/only-export-components */
import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  type PropsWithChildren,
} from 'react';

interface IntelligenceMetadata {
  modelVersion: string;
  lastRecalculated: string;
  dataCoverageWindow: string;
}

interface IntelligenceContextValue {
  company: string;
  companies: string[];
  selectedTimeRange: string;
  timeRanges: string[];
  activeScenario: string;
  scenarioOptions: string[];
  snapshotIndex: number;
  compareToLastSnapshot: boolean;
  multiQuarterOverlay: boolean;
  metadata: IntelligenceMetadata;
  setCompany: (value: string) => void;
  setSelectedTimeRange: (value: string) => void;
  setActiveScenario: (value: string) => void;
  setSnapshotIndex: (value: number) => void;
  setCompareToLastSnapshot: (value: boolean) => void;
  setMultiQuarterOverlay: (value: boolean) => void;
  setMetadata: (partial: Partial<IntelligenceMetadata>) => void;
}

const DEFAULT_METADATA: IntelligenceMetadata = {
  modelVersion: 'FORECAST_v1',
  lastRecalculated: 'Awaiting refresh',
  dataCoverageWindow: 'Last 90 days',
};

const IntelligenceContext = createContext<IntelligenceContextValue | undefined>(undefined);

export function IntelligenceProvider({ children }: PropsWithChildren) {
  const [company, setCompany] = useState('Current Tenant');
  const [selectedTimeRange, setSelectedTimeRange] = useState('Last 90 days');
  const [activeScenario, setActiveScenario] = useState('Baseline');
  const [snapshotIndex, setSnapshotIndex] = useState(100);
  const [compareToLastSnapshot, setCompareToLastSnapshot] = useState(false);
  const [multiQuarterOverlay, setMultiQuarterOverlay] = useState(false);
  const [metadata, setMetadataState] = useState<IntelligenceMetadata>(DEFAULT_METADATA);

  const companies = useMemo(() => ['Current Tenant', 'Portfolio Rollup', 'Sandbox Tenant'], []);
  const timeRanges = useMemo(() => ['Last 90 days', 'Last 6 months', 'Last 12 months'], []);
  const scenarioOptions = useMemo(() => {
    const defaults = ['Baseline', 'Shock Simulation', 'Decision Scenario', 'Ask Resilytics'];
    return Array.from(new Set([activeScenario, ...defaults]));
  }, [activeScenario]);

  const setMetadata = useCallback((partial: Partial<IntelligenceMetadata>) => {
    setMetadataState((previous) => ({ ...previous, ...partial }));
  }, []);

  const value = useMemo<IntelligenceContextValue>(
    () => ({
      company,
      companies,
      selectedTimeRange,
      timeRanges,
      activeScenario,
      scenarioOptions,
      snapshotIndex,
      compareToLastSnapshot,
      multiQuarterOverlay,
      metadata,
      setCompany,
      setSelectedTimeRange,
      setActiveScenario,
      setSnapshotIndex,
      setCompareToLastSnapshot,
      setMultiQuarterOverlay,
      setMetadata,
    }),
    [
      company,
      companies,
      selectedTimeRange,
      timeRanges,
      activeScenario,
      scenarioOptions,
      snapshotIndex,
      compareToLastSnapshot,
      multiQuarterOverlay,
      metadata,
      setMetadata,
    ],
  );

  return <IntelligenceContext.Provider value={value}>{children}</IntelligenceContext.Provider>;
}

export function useIntelligenceContext(): IntelligenceContextValue {
  const context = useContext(IntelligenceContext);
  if (!context) {
    throw new Error('useIntelligenceContext must be used inside IntelligenceProvider.');
  }
  return context;
}
