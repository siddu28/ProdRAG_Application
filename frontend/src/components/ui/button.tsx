import * as React from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import {twMerge} from "tailwind-merge";

const styles=cva("btn inline-flex items-center justify-center gap-2 font-bold transition disabled:opacity-60",{
  variants:{variant:{default:"gold",outline:"outlined",ghost:"ghost"},size:{default:"h-11 px-5",icon:"size-10",lg:"h-[54px] w-full px-6"}},
  defaultVariants:{variant:"default",size:"default"}
});
export function Button({className,variant,size,asChild=false,...props}:React.ComponentProps<"button"> & VariantProps<typeof styles> & {asChild?:boolean}){
  const Comp=asChild?Slot:"button";
  return <Comp className={twMerge(styles({variant,size}),className)} {...props}/>;
}
