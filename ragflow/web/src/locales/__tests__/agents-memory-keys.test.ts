// Added by agents-memory; see ragflow/UPSTREAM.md
import en from '../en';
import zh from '../zh';
import zhTw from '../zh-traditional';

// agents-memory member mode (P5-8): chip and Begin-node keys in every locale it ships.
const KEYS = [
  'header.workspaceTeam',
  'header.workspacePersonal',
  'header.workspaceSwitch',
  'header.workspaceAnnotations',
  'header.workspaceMemory',
  'header.workspaceManage',
  'flow.conversationalModeShort',
  'flow.taskModeShort',
  'flow.webhookModeShort',
];
const RETIRED = [
  'header.workbench',
  'header.workspaceGuide',
  'knowledgeDetails.conversationalModeShort',
];
const get = (o: any, k: string) =>
  k.split('.').reduce((v, p) => v?.[p], o.translation);

it.each([
  ['en', en],
  ['zh', zh],
  ['zh-traditional', zhTw],
])('%s carries the agents-memory keys', (_, loc) => {
  for (const k of KEYS) expect(get(loc, k)).toBeTruthy();
  for (const k of RETIRED) expect(get(loc, k)).toBeUndefined();
});
