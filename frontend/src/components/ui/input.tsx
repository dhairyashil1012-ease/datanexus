import * as React from 'react'

import { cn } from '@/lib/utils'

function Input({ className, type, ...props }: React.ComponentProps<'input'>) {
  return (
    <input
      type={type}
      className={cn(
        'flex h-9 w-full min-w-0 rounded-md border border-line-subtlest bg-bg-surface px-3 py-1 text-sm text-txt shadow-xs transition-colors outline-none',
        'placeholder:text-txt-subtlest hover:border-line-subtle',
        'focus-visible:border-line-primary focus-visible:ring-2 focus-visible:ring-ring-primary',
        'disabled:cursor-not-allowed disabled:bg-bg-disabled disabled:text-txt-disabled disabled:border-line-disabled',
        className,
      )}
      {...props}
    />
  )
}

export { Input }
