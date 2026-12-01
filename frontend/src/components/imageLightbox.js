/**
 * 图片灯箱组件
 * 使用事件委托监听文章与新闻正文中的图片点击，兼容 loading="lazy" 与 HTMX 局部切换
 */
export default function imageLightbox() {
  return {
    showLightbox: false,
    currentImage: '',
    currentAlt: '',
    _boundClickHandler: null,

    init() {
      if (this._boundClickHandler) return;

      this._boundClickHandler = (e) => {
        const img = e.target && e.target.closest
          ? e.target.closest('.entry-content img, .editorial-article-body img')
          : null;
        if (!img) return;
        if (img.closest('.editorial-video-card')) return;

        const src = img.currentSrc || img.getAttribute('src') || '';
        const alt = (img.getAttribute('alt') || '').trim();
        if (!src) return;

        // 排除 badge 徽标类小图
        const lowerSrc = src.toLowerCase();
        const lowerAlt = alt.toLowerCase();
        const isBadge =
          lowerSrc.includes('badge.svg') ||
          lowerSrc.includes('shields.io') ||
          lowerSrc.includes('/badge/') ||
          lowerAlt.includes('badge');
        if (isBadge) return;

        // 仅在图片已加载完成且确认是极小图标（< 120px）时跳过，避免 lazy 图片 naturalWidth===0 被误过滤
        const isTinyIcon =
          img.complete &&
          img.naturalWidth > 0 &&
          (img.naturalWidth < 120 || img.naturalHeight < 120);
        if (isTinyIcon) return;

        e.preventDefault();
        e.stopPropagation();
        this.openLightbox(src, alt);
      };

      document.addEventListener('click', this._boundClickHandler);
    },

    destroy() {
      if (this._boundClickHandler) {
        document.removeEventListener('click', this._boundClickHandler);
        this._boundClickHandler = null;
      }
      document.body.style.overflow = '';
    },

    openLightbox(src, alt) {
      this.currentImage = src;
      this.currentAlt = alt;
      this.showLightbox = true;
      document.body.style.overflow = 'hidden';
    },

    closeLightbox() {
      this.showLightbox = false;
      document.body.style.overflow = '';
    },

    handleKeydown(e) {
      if (e.key === 'Escape' && this.showLightbox) {
        this.closeLightbox();
      }
    }
  };
}
