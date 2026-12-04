import { Toaster as Sonner, type ToasterProps } from 'sonner'
import { useTheme } from '@/theme/redxColors'

function Toaster(props: ToasterProps) {
  const [theme] = useTheme()
  return (
    <Sonner
      theme={theme}
      className="toaster group"
      style={
        {
          '--normal-bg': 'var(--rx-bg-invert)',
          '--normal-text': 'var(--rx-txt-on-invert)',
          '--normal-border': 'var(--rx-border-invert)',
        } as React.CSSProperties
      }
      {...props}
    />
  )
}

export { Toaster }
