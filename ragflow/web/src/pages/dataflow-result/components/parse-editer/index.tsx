import { CheckedState } from '@radix-ui/react-checkbox';
import { FormatPreserveEditorProps } from './interface';
import { ArrayContainer } from './json-parser';
import { ObjectContainer } from './object-parser';

const FormatPreserveEditor = ({
  initialValue,
  onSave,
  className,
  isChunck,
  handleCheckboxClick,
  selectedChunkIds,
  textMode,
  clickChunk,
  isReadonly,
  newChunkIndex,
}: FormatPreserveEditorProps) => {
  const escapeNewlines = (text: string) => {
    return text.replace(/\n/g, '\\n');
  };
  const unescapeNewlines = (text: string) => {
    return text.replace(/\\n/g, '\n');
  };
  const handleCheck = (e: CheckedState, id: string | number) => {
    handleCheckboxClick?.(id, e === 'indeterminate' ? false : e);
  };
  const isArrayFormat =
    initialValue.key === 'json' || initialValue.key === 'chunks';
  const isTextFormat =
    initialValue.key === 'text' || initialValue.key === 'html';

  return (
    <div className="editor-container">
      {isArrayFormat && (
        <ArrayContainer
          isReadonly={isReadonly}
          className={className}
          initialValue={initialValue}
          handleCheck={handleCheck}
          selectedChunkIds={selectedChunkIds}
          onSave={onSave}
          escapeNewlines={escapeNewlines}
          unescapeNewlines={unescapeNewlines}
          textMode={textMode}
          isChunck={isChunck}
          clickChunk={clickChunk}
          newChunkIndex={newChunkIndex}
        />
      )}

      {isTextFormat && (
        <ObjectContainer
          isReadonly={isReadonly}
          className={className}
          initialValue={initialValue}
          handleCheck={handleCheck}
          onSave={onSave}
          escapeNewlines={escapeNewlines}
          unescapeNewlines={unescapeNewlines}
          textMode={textMode}
          isChunck={isChunck}
          clickChunk={clickChunk}
        />
      )}
    </div>
  );
};

export default FormatPreserveEditor;
