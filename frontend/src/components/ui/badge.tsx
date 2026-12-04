import * as React from 'react'
import { cva, type VariantProps } from 'class-variance-authority'

import { cn } from '@/lib/utils'

const badgeVariants = cva(
  'inline-flex items-center rounded-md border px-2 py-0.5 text-xs font-medium transition-colors w-fit whitespace-nowrap gap-1',
  {
    variants: {
      variant: {
        default: 'border-transparent bg-primary text-txt-button-invert',
        secondary: 'border-line-subtlest bg-bg-grey-100 text-txt-subtle',
        destructive: 'border-transparent bg-red text-txt-button-invert',
        success: 'border-transparent bg-green text-txt-button-invert',
        warning: 'border-transparent bg-yellow text-txt',
        outline: 'border-line-subtlest text-txt-subtle',
      },
    },
    defaultVariants: {
      variant: 'default',
    },
  },
)

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />
}

export { Badge, badgeVariants }
