import { fireEvent, render, screen } from '@testing-library/react';
import React from 'react';
import { TreeView, type TreeDataItem } from '../tree-view';

describe('TreeView', () => {
  it('forwards its root ref and reports selected leaf items', () => {
    const rootRef = React.createRef<HTMLDivElement>();
    const onSelectChange = jest.fn();
    const onClick = jest.fn();
    const leaf: TreeDataItem = { id: 'leaf', name: 'Leaf', onClick };

    render(
      <TreeView ref={rootRef} data={leaf} onSelectChange={onSelectChange} />,
    );

    fireEvent.click(screen.getByText('Leaf'));

    expect(rootRef.current).toBe(screen.getByRole('tree'));
    expect(onSelectChange).toHaveBeenCalledWith(leaf);
    expect(onClick).toHaveBeenCalledTimes(1);
  });

  it('lets the chevron expand a branch without selecting it in split-click mode', () => {
    const onSelectChange = jest.fn();
    const onExpand = jest.fn();
    const onClick = jest.fn();

    render(
      <TreeView
        data={{
          id: 'parent',
          name: 'Parent',
          hasChildren: true,
          children: [{ id: 'child', name: 'Child' }],
          onExpand,
          onClick,
        }}
        expandOnRowClick={false}
        onSelectChange={onSelectChange}
      />,
    );

    fireEvent.click(screen.getByRole('button'));
    expect(screen.getByText('Child')).toBeInTheDocument();
    expect(onExpand).toHaveBeenCalledTimes(1);
    expect(onClick).not.toHaveBeenCalled();
    expect(onSelectChange).not.toHaveBeenCalled();

    fireEvent.click(screen.getByText('Parent'));
    expect(onClick).toHaveBeenCalledTimes(1);
    expect(onSelectChange).toHaveBeenCalledWith(
      expect.objectContaining({ id: 'parent', name: 'Parent' }),
    );
  });
});
