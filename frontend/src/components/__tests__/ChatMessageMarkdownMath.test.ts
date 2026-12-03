import { describe, expect, it } from 'vitest';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import Markdown from 'react-markdown';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import { REMARK_MATH_OPTIONS } from '../../constants';

// Renders markdown with the same math plugins as ChatMessageMarkdown.
const render = (markdown: string) =>
  renderToStaticMarkup(
    createElement(Markdown, {
      remarkPlugins: [[remarkMath, REMARK_MATH_OPTIONS]],
      rehypePlugins: [rehypeKatex],
      children: markdown,
    })
  );

describe('ChatMessageMarkdown math handling', () => {
  it('does not render text between single dollar signs as math', () => {
    const html = render('It costs $5 and $10 in total.');
    expect(html).not.toContain('katex');
    expect(html).toContain('$5 and $10');
  });

  it('keeps $ in code blocks without adding escape characters', () => {
    const html = render('```php\n$name = "a";\necho $name;\n```');
    expect(html).not.toContain('katex');
    expect(html).not.toContain('\\$');
    expect(html).toContain('$name = &quot;a&quot;;');
  });

  it('keeps $ in inline code without adding escape characters', () => {
    const html = render('Use `$HOME` and `$PATH`.');
    expect(html).not.toContain('katex');
    expect(html).toContain('<code>$HOME</code>');
  });

  it('still renders $$...$$ as math', () => {
    expect(render('$$x^2 + y^2$$')).toContain('katex');
  });
});
