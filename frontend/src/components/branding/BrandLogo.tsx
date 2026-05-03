import logoLightPng from '../../assets/logos/logo-wordmark-light.png';

export type BrandLogoVariant = 'premium-color' | 'premium-mono-dark' | 'premium-mono-light';

export const DEFAULT_BRAND_LOGO_VARIANT: BrandLogoVariant = 'premium-color';

const logoMap: Record<BrandLogoVariant, string> = {
  'premium-color': logoLightPng,
  'premium-mono-dark': logoLightPng,
  'premium-mono-light': logoLightPng,
};

interface BrandLogoProps {
  variant?: BrandLogoVariant;
  width?: number;
  className?: string;
  alt?: string;
}

export function BrandLogo({
  variant = DEFAULT_BRAND_LOGO_VARIANT,
  width = 190,
  className = '',
  alt = 'Resilytics logo',
}: BrandLogoProps) {
  return (
    <img
      src={logoMap[variant]}
      alt={alt}
      width={width}
      className={`select-none object-contain ${className}`.trim()}
      loading="eager"
      decoding="async"
    />
  );
}
