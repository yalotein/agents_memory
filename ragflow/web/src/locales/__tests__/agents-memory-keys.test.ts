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
  // viewer annotation panel (P9-3)
  'amAnnotations.toggle',
  'amAnnotations.annotate',
  'amAnnotations.new',
  'amAnnotations.quote',
  'amAnnotations.comment',
  'amAnnotations.visibility',
  'amAnnotations.private',
  'amAnnotations.team',
  'amAnnotations.save',
  'amAnnotations.cancel',
  'amAnnotations.delete',
  'amAnnotations.deleteTitle',
  'amAnnotations.deleteBody',
  'amAnnotations.deleteOthersBody',
  'amAnnotations.empty',
  'amAnnotations.loadFailed',
  'amAnnotations.notFound',
  'amAnnotations.page',
  'amAnnotations.showInDocument',
  'amAnnotations.showingPage',
  'amAnnotations.onePageOnly',
  'amAnnotations.tooLong',
  'amAnnotations.saved',
  'amAnnotations.deleted',
  'amAnnotations.restored',
  'amAnnotations.notSaved',
  'amAnnotations.unavailable',
  'amAnnotations.you',
  'amAnnotations.teammate',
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
