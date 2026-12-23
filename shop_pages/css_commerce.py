"""Shop styles: collection grid, cards, quick view, bag and profile drawers."""

CSS_COMMERCE = r"""
.collection,
.atelier,
.lookbook,
.story,
.newsletter {
  padding: clamp(64px, 9vw, 124px) var(--gutter);
}

.section-head {
  max-width: 760px;
  margin-bottom: clamp(28px, 4vw, 46px);
}

.section-head h2 {
  margin-bottom: 16px;
  font-size: clamp(2.3rem, 4.8vw, 4rem);
}

.section-head p:not(.eyebrow) {
  max-width: 56ch;
  color: var(--ink-soft);
}

/* Collection */

.collection {
  background: var(--paper);
}

.filter-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 18px;
}

.filter-chip {
  padding: 10px 18px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: transparent;
  color: var(--ink-soft);
  font-size: 0.72rem;
  font-weight: 600;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  transition: background 0.2s ease, color 0.2s ease, border-color 0.2s ease;
}

.filter-chip:hover {
  border-color: var(--ink);
  color: var(--ink);
}

.filter-chip[aria-pressed="true"] {
  background: var(--ink);
  border-color: var(--ink);
  color: var(--paper);
}

.collection-status {
  min-height: 1.4em;
  margin-bottom: 26px;
  color: var(--ink-soft);
  font-size: 0.78rem;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}

.product-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(250px, 1fr));
  gap: clamp(18px, 2.4vw, 34px);
}

.product-card {
  display: flex;
  flex-direction: column;
}

.card-media {
  position: relative;
  overflow: hidden;
  aspect-ratio: 4 / 5;
  border-radius: var(--radius);
  background: var(--sand);
}

.card-media img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  transition: transform 0.7s cubic-bezier(0.2, 0.7, 0.2, 1);
}

.product-card:hover .card-media img {
  transform: scale(1.045);
}

.badge {
  position: absolute;
  top: 14px;
  left: 14px;
  padding: 6px 12px;
  border-radius: 999px;
  background: rgba(251, 247, 239, 0.92);
  color: var(--ink);
  font-size: 0.62rem;
  font-weight: 600;
  letter-spacing: 0.16em;
  text-transform: uppercase;
}

.wish-button {
  position: absolute;
  top: 12px;
  right: 12px;
  display: grid;
  place-items: center;
  width: 40px;
  height: 40px;
  border: 0;
  border-radius: 50%;
  background: rgba(251, 247, 239, 0.92);
  color: var(--ink);
  transition: transform 0.2s ease, background 0.2s ease, color 0.2s ease;
}

.wish-button:hover {
  transform: scale(1.06);
}

.wish-button[aria-pressed="true"] {
  background: var(--terracotta);
  color: #fff;
}

.product-info {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 16px 4px 0;
}

.product-category {
  color: var(--ink-soft);
  font-size: 0.64rem;
  font-weight: 600;
  letter-spacing: 0.2em;
  text-transform: uppercase;
}

.product-info h3 {
  font-size: 1.45rem;
}

.price {
  font-weight: 600;
  letter-spacing: 0.02em;
}

.price s,
.quick-price s {
  margin-left: 8px;
  color: var(--ink-soft);
  font-weight: 400;
}

.card-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 6px;
}

/* Dialogs and drawers */

dialog {
  color: var(--ink);
}

dialog::backdrop {
  background: rgba(20, 17, 13, 0.55);
  backdrop-filter: blur(3px);
}

dialog.drawer {
  position: fixed;
  inset: 0 0 0 auto;
  width: min(470px, 100vw);
  max-width: 100vw;
  height: 100dvh;
  max-height: 100dvh;
  margin: 0;
  padding: 0;
  border: 0;
  background: var(--paper);
  box-shadow: var(--shadow);
  overflow: hidden;
}

dialog.drawer[open] {
  display: flex;
  flex-direction: column;
  animation: drawer-in 0.35s cubic-bezier(0.2, 0.7, 0.2, 1);
}

dialog.product-dialog {
  position: fixed;
  inset: 0;
  width: min(920px, calc(100vw - 28px));
  max-width: none;
  height: auto;
  max-height: min(88dvh, 760px);
  margin: auto;
  padding: 0;
  border: 0;
  border-radius: var(--radius);
  background: var(--paper);
  box-shadow: var(--shadow);
  overflow: auto;
}

dialog.product-dialog[open] {
  display: block;
  animation: pop-in 0.28s cubic-bezier(0.2, 0.7, 0.2, 1);
}

@keyframes drawer-in {
  from {
    opacity: 0;
    transform: translateX(48px);
  }
  to {
    opacity: 1;
    transform: none;
  }
}

@keyframes pop-in {
  from {
    opacity: 0;
    transform: translateY(14px) scale(0.985);
  }
  to {
    opacity: 1;
    transform: none;
  }
}

.drawer-head {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 20px 26px;
  border-bottom: 1px solid var(--line);
  background: var(--paper);
}

.drawer-head h2 {
  font-size: 1.75rem;
  font-weight: 500;
}

.close-button {
  flex: none;
  width: 38px;
  height: 38px;
  border-radius: 50%;
  font-size: 1.35rem;
  line-height: 1;
}

/* Quick view */

.product-detail {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: clamp(18px, 3vw, 34px);
  padding: 22px 26px 30px;
}

.product-detail > .muted {
  grid-column: 1 / -1;
}

.quick-media img {
  width: 100%;
  height: auto;
  border-radius: var(--radius-sm);
  background: var(--sand);
}

.quick-info {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.quick-price {
  font-family: var(--serif);
  font-size: 1.8rem;
  line-height: 1;
}

.quick-colors,
.quick-sizes {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin: 0;
  padding: 0;
  border: 0;
}

.quick-colors legend,
.quick-sizes legend {
  width: 100%;
  margin-bottom: 2px;
  padding: 0;
  color: var(--ink-soft);
  font-size: 0.64rem;
  font-weight: 600;
  letter-spacing: 0.18em;
  text-transform: uppercase;
}

.color-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 0.82rem;
}

.swatch {
  display: inline-block;
  width: 16px;
  height: 16px;
  border: 1px solid var(--line);
  border-radius: 50%;
}

.size-option {
  min-width: 44px;
  padding: 9px 14px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: transparent;
  font-size: 0.74rem;
  letter-spacing: 0.08em;
  transition: background 0.2s ease, color 0.2s ease, border-color 0.2s ease;
}

.size-option:hover {
  border-color: var(--ink);
}

.size-option[aria-pressed="true"] {
  background: var(--ink);
  border-color: var(--ink);
  color: var(--paper);
}

.quick-note {
  min-height: 1.2em;
  color: var(--terracotta-dark);
  font-size: 0.82rem;
}

#add-to-bag {
  width: 100%;
}

/* Bag */

.ship {
  flex: none;
  padding: 16px 26px 14px;
  border-bottom: 1px solid var(--line);
  background: var(--cream);
}

.ship-note {
  margin-bottom: 8px;
  color: var(--ink-soft);
  font-size: 0.8rem;
}

.ship-track {
  height: 4px;
  overflow: hidden;
  border-radius: 999px;
  background: rgba(30, 27, 22, 0.12);
}

.ship-bar {
  display: block;
  width: 0;
  height: 100%;
  border-radius: 999px;
  background: var(--terracotta);
  transition: width 0.35s ease;
}

.cart-items {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 18px;
  padding: 18px 26px;
  overflow: auto;
}

.cart-items:empty {
  display: none;
}

.cart-line {
  display: grid;
  grid-template-columns: 60px minmax(0, 1fr) auto;
  gap: 14px;
  align-items: start;
  padding-bottom: 18px;
  border-bottom: 1px solid var(--line);
}

.cart-line img {
  width: 60px;
  height: 75px;
  object-fit: cover;
  border-radius: 8px;
  background: var(--sand);
}

.cart-line-name {
  font-family: var(--serif);
  font-size: 1.2rem;
  line-height: 1.1;
}

.cart-line-info .muted {
  margin-top: 2px;
  font-size: 0.78rem;
}

.qty {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  margin-top: 8px;
  font-size: 0.82rem;
}

.qty-button {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  border: 1px solid var(--line);
  border-radius: 50%;
  background: transparent;
  font-size: 0.9rem;
  line-height: 1;
}

.qty-button:hover {
  border-color: var(--ink);
  background: rgba(30, 27, 22, 0.05);
}

.cart-line-end {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 8px;
  font-size: 0.86rem;
  font-weight: 600;
  white-space: nowrap;
}

.cart-empty {
  flex: 1;
  padding: 30px 26px;
  color: var(--ink-soft);
  font-size: 0.9rem;
}

.cart-foot {
  flex: none;
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: auto;
  padding: 18px 26px 26px;
  border-top: 1px solid var(--line);
  background: var(--paper);
}

.cart-total {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  color: var(--ink-soft);
  font-size: 0.74rem;
  font-weight: 600;
  letter-spacing: 0.14em;
  text-transform: uppercase;
}

.cart-total strong {
  color: var(--ink);
  font-family: var(--serif);
  font-size: 1.6rem;
  font-weight: 600;
  letter-spacing: 0;
  text-transform: none;
}

.cart-note {
  color: var(--ink-soft);
  font-size: 0.8rem;
}

.cart-note:empty {
  display: none;
}

/* Profile */

.profile-dialog {
  width: min(440px, 100vw);
}

#profile-form-wrap,
.profile-view {
  padding: 22px 26px 28px;
  overflow: auto;
}

.profile-form {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 14px;
}

.profile-form label,
.signup label {
  margin-top: 8px;
  color: var(--ink-soft);
  font-size: 0.66rem;
  font-weight: 600;
  letter-spacing: 0.16em;
  text-transform: uppercase;
}

.signup label {
  display: block;
  margin: 0 0 8px;
}

.profile-form input,
.signup input {
  width: 100%;
  padding: 13px 16px;
  border: 1px solid var(--line);
  border-radius: var(--radius-sm);
  background: #fff;
  font-size: 0.95rem;
}

.profile-form input:focus-visible,
.signup input:focus-visible {
  border-color: var(--terracotta);
}

.profile-form .button {
  align-self: flex-start;
  margin-top: 14px;
}

.profile-note {
  min-height: 1.3em;
  margin-top: 2px;
  color: var(--terracotta-dark);
  font-size: 0.84rem;
}

.profile-card {
  display: flex;
  align-items: center;
  gap: 16px;
  margin-bottom: 16px;
  padding: 18px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: #fff;
}

.profile-avatar {
  flex: none;
  display: grid;
  place-items: center;
  width: 56px;
  height: 56px;
  border-radius: 50%;
  background: var(--terracotta);
  color: #fff;
  font-family: var(--serif);
  font-size: 1.7rem;
  line-height: 1;
}

.profile-card h3 {
  font-size: 1.5rem;
}

.profile-card p {
  font-size: 0.86rem;
}

@media (max-width: 640px) {
  .product-detail {
    grid-template-columns: 1fr;
  }

  .product-grid {
    grid-template-columns: repeat(auto-fill, minmax(210px, 1fr));
  }
}
"""
