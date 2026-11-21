// Added by agents-memory; see ragflow/UPSTREAM.md
import type { AppConf } from '@/hooks/logic-hooks';
import { render, screen } from '@testing-library/react';
import DatasetSettings from './index';

let mockConf: AppConf;
// Stable objects: the page's effects depend on them, so fresh ones would loop renders.
const mockDetails = { knowledgeDetails: {}, loading: false };
const mockSourceInfo = { dataSourceInfo: {} };
jest.mock('@/hooks/logic-hooks', () => ({ useFetchAppConf: () => mockConf }));
jest.mock('@/hooks/use-knowledge-request', () => ({
  useUpdateKnowledge: () => ({
    saveKnowledgeConfiguration: jest.fn(),
    loading: false,
  }),
}));
jest.mock('./hooks', () => ({
  useFetchKnowledgeConfigurationOnMount: () => mockDetails,
}));
jest.mock('@/pages/user-setting/data-source/constant', () => ({
  useDataSourceInfo: () => mockSourceInfo,
}));
jest.mock('./components/link-data-source', () => () => (
  <div data-testid="link-data-source" />
));
jest.mock('./general-form', () => ({ GeneralForm: () => null }));
jest.mock('./chunk-method-form', () => ({ ChunkMethodForm: () => null }));
jest.mock('./chunk-method-learn-more', () => () => null);
jest.mock('./configuration/common-item', () => ({
  ChunkMethodItem: () => null,
}));
jest.mock('@/components/parse-type-form-field', () => ({
  ParseTypeItem: () => null,
}));
jest.mock('@/components/data-pipeline-select', () => ({
  DataFlowSelect: () => null,
}));
jest.mock('react-router', () => ({ useParams: () => ({ id: 'ds-1' }) }));

it('member mode renders no data-source control', () => {
  mockConf = { appName: 'RAGFlow', workbenchUrl: '/workbench' };
  render(<DatasetSettings />);
  expect(screen.getByTestId('ds-settings-page-save-btn')).toBeInTheDocument();
  expect(screen.queryByTestId('link-data-source')).toBeNull();
});

it('renders no data-source control before conf.json loads', () => {
  mockConf = {} as AppConf;
  render(<DatasetSettings />);
  expect(screen.queryByTestId('link-data-source')).toBeNull();
});

it('operator mode keeps the data-source control', () => {
  mockConf = { appName: 'RAGFlow' };
  render(<DatasetSettings />);
  expect(screen.getByTestId('link-data-source')).toBeInTheDocument();
});
