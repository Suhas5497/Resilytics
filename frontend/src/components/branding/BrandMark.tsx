import logoMarkPng from '../../assets/logos/resilytics-mark-tile.svg';

export type BrandMarkVariant =
  | 'premium-color'
  | 'premium-mono-dark'
  | 'premium-mono-light';

// Change this constant to swap the default logo globally.
export const DEFAULT_BRAND_MARK_VARIANT: BrandMarkVariant = 'premium-color';

const logoMap: Record<BrandMarkVariant, string> = {
  'premium-color': logoMarkPng,
  'premium-mono-dark': logoMarkPng,
  'premium-mono-light': logoMarkPng,
};

interface BrandMarkProps {
  variant?: BrandMarkVariant;
  size?: number;
  className?: string;
  alt?: string;
}

export function BrandMark({
  variant = DEFAULT_BRAND_MARK_VARIANT,
  size = 32,
  className = '',
  alt = 'Resilytics logo mark',
}: BrandMarkProps) {
  return (
    <img
      src={logoMap[variant]}
      alt={alt}
      width={size}
      height={size}
      className={`select-none object-contain ${className}`.trim()}
      loading="eager"
      decoding="async"
    />
  );
}
