import { fireEvent, render, waitFor } from '@testing-library/react';
import { FileUpload } from './file-upload';

describe('FileUpload callback updates', () => {
  it('uses the current upload callback after the prop changes', async () => {
    const requestAnimationFrameOriginal = globalThis.requestAnimationFrame;
    if (!requestAnimationFrameOriginal) {
      globalThis.requestAnimationFrame = (callback) =>
        setTimeout(() => callback(performance.now()), 0) as unknown as number;
    }

    const firstUpload = jest.fn().mockResolvedValue(undefined);
    const currentUpload = jest.fn().mockResolvedValue(undefined);
    const file = new File(['test'], 'test.txt', { type: 'text/plain' });
    const { container, rerender } = render(
      <FileUpload onUpload={firstUpload} />,
    );

    rerender(<FileUpload onUpload={currentUpload} />);
    const input = container.querySelector('input[type="file"]');
    expect(input).not.toBeNull();
    fireEvent.change(input as HTMLInputElement, { target: { files: [file] } });

    await waitFor(() => {
      expect(currentUpload).toHaveBeenCalledWith([file], expect.any(Object));
    });
    expect(firstUpload).not.toHaveBeenCalled();

    if (!requestAnimationFrameOriginal) {
      delete (
        globalThis as { requestAnimationFrame?: typeof requestAnimationFrame }
      ).requestAnimationFrame;
    }
  });
});
