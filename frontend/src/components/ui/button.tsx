import * as React from 'react'
import { Slot } from '@radix-ui/react-slot'
import { cva, type VariantProps } from 'class-variance-authority'

import { cn } from '@/lib/utils'

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-md text-sm font-medium transition-colors disabled:pointer-events-none disabled:bg-bg-disabled disabled:text-txt-disabled disabled:border-line-disabled [&_svg]:pointer-events-none [&_svg]:size-4 [&_svg]:shrink-0 outline-none focus-visible:ring-2 focus-visible:ring-ring-primary focus-visible:ring-offset-1",
  {
    variants: {
      variant: {
        default: 'bg-primary text-txt-button-invert shadow-xs hover:bg-primary-dark active:bg-primary-darker focus-visible:ring-ring-primary',
        destructive:
          'bg-red text-txt-button-invert shadow-xs hover:bg-red-dark active:bg-red-darker focus-visible:ring-ring-red',
        outline:
          'border border-line-subtle bg-bg-surface text-txt shadow-xs hover:bg-bg-grey-100 active:bg-bg-grey-200 focus-visible:ring-ring-secondary',
        secondary:
          'border border-line-subtlest bg-bg-grey-100 text-txt shadow-xs hover:bg-bg-grey-200 active:bg-bg-grey-300 focus-visible:ring-ring-secondary',
        ghost: 'text-txt-subtle hover:bg-bg-grey-100 hover:text-txt active:bg-bg-grey-200 focus-visible:ring-ring-primary',
        link: 'text-primary-text underline-offset-4 hover:underline focus-visible:ring-ring-primary',
      },
      size: {
        default: 'h-9 px-4 py-2',
        sm: 'h-8 rounded-md px-3 text-xs',
        lg: 'h-10 rounded-md px-8',
        icon: 'h-9 w-9',
      },
    },
    defaultVariants: {
      variant: 'default',
      size: 'default',
    },
  },
)

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  asChild?: boolean
}

function Button({ className, variant, size, asChild = false, ...props }: ButtonProps) {
  const Comp = asChild ? Slot : 'button'
  return (
    <Comp className={cn(buttonVariants({ variant, size, className }))} {...props} />
  )
}

export { Button, buttonVariants }
