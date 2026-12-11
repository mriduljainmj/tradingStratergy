import { AfterViewInit, Directive, ElementRef, OnDestroy, inject } from '@angular/core';

/**
 * Lets a wide data table collapse into stacked cards on phones. Each cell gets a
 * `data-label` copied from its column header; the `table.cards` rules in
 * styles.scss show those labels beside the values below 640px. Desktop layout is
 * untouched.
 */
@Directive({ selector: 'table[axCards]', host: { class: 'cards' } })
export class CardTable implements AfterViewInit, OnDestroy {
  private table = inject<ElementRef<HTMLTableElement>>(ElementRef).nativeElement;
  private observer?: MutationObserver;
  private frame = 0;
  ngAfterViewInit() {
    this.label();
    this.observer = new MutationObserver(() => {
      cancelAnimationFrame(this.frame);
      this.frame = requestAnimationFrame(() => this.label());
    });
    this.observer.observe(this.table, { childList: true, subtree: true });
  }
  ngOnDestroy() {
    this.observer?.disconnect();
    cancelAnimationFrame(this.frame);
  }
  private label() {
    const heads = Array.from(this.table.querySelectorAll('thead th')).map(
      (th) => th.textContent?.trim() || '',
    );
    this.table.querySelectorAll('tbody tr').forEach((row) => {
      Array.from(row.children).forEach((cell, i) => {
        if (!(cell instanceof HTMLElement) || cell.hasAttribute('colspan')) return;
        const text = heads[i] || '';
        if (cell.dataset['label'] !== text) cell.dataset['label'] = text;
      });
    });
  }
}
