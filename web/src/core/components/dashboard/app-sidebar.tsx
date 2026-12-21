import * as React from "react"
import { LayoutDashboard, ScanEye, Settings, SquarePen } from "lucide-react"

// import { NavDocuments } from "@/core/components/dashboard/nav-documents"
import { NavMain } from "@/core/components/dashboard/nav-main"
// import { NavSecondary } from "@/core/components/dashboard/nav-secondary"
import { NavUser } from "@/core/components/dashboard/nav-user"
import { DataAttribution } from "@/core/components/DataAttribution"
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebar,
} from "@/core/components/ui/sidebar"
import { Separator } from "@/core/components/ui/separator"
import HunterEyesHorizontalLogo from "@/assets/huntereyes-horizontal.png"
import { haptics } from "@/core/lib/haptics"

const data = {
  navMain: [
    // {
    //   title: "Data Actions",
    //   url: "/settings",
    //   icon: Settings,
    //   items: [
    //     {
    //       title: "Clear Data",
    //       url: "/clear-data",
    //     },
    //     {
    //       title: "Convert Scouting JSON Data",
    //       url: "/parse-data",
    //     }
    //   ]
    // },
    {
      title: "Data Actions",
      url: "#",
      icon: Settings,
      items: [
        {
          title: "Clear Data",
          url: "/clear-data",
        },
        {
          title: "JSON Data Transfer",
          url: "/json-transfer",
        },
        {
          title: "QR Data Transfer",
          url: "/qr-transfer",
        },
        {
          title: "WiFi Transfer (Beta)",
          url: "/peer-transfer",
        },
        {
          title: "API Data",
          url: "/api-data",
        }
      ]
    },
    {
      title: "Strategy",
      url: "#",
      icon: SquarePen,
      items: [
        {
          title: "Strategy Overview",
          url: "/strategy-overview",
        },
        {
          title: "Match Strategy",
          url: "/match-strategy",
        },
        {
          title: "Match Schedule",
          url: "/match-schedule",
        },
        {
          title: "Match Validation",
          url: "/match-validation",
        },
        {
          title: "Team Stats",
          url: "/team-stats",
        },
        {
          title: "Statistics",
          url: "/statistics",
        },
        {
          title: "Pit Scouting",
          url: "/pit-scouting",
        },
        {
          title: "Pick Lists",
          url: "/pick-list",
        }
      ],
    },
    {
      title: "Video Scout",
      url: "#",
      icon: ScanEye,
      items: [
        {
          title: "Scout Dashboard",
          url: "/",
        },
        {
          title: "Scouting Database",
          url: "/video-scout?view=teams",
        },
        {
          title: "Match Reports",
          url: "/video-scout?view=matches",
        },
        {
          title: "Predict a Match",
          url: "/video-scout?view=predict",
        },
      ],
    },
    {
      title: "Scout Management",
      url: "#",
      icon: LayoutDashboard,
      items: [
        {
          title: "Scout Dashboard",
          url: "/scout-management",
        },
        {
          title: "Achievements",
          url: "/achievements",
        },
        {
          title: "Assign Pit Scouting",
          url: "/pit-assignments",
        },
        ...(import.meta.env.DEV ? [{
          title: "Dev Utilities",
          url: "/dev-utilities",
        }] : [])
      ],
    },
  ],
  navSecondary: [
    {
      title: "Get Help (WIP)",
      url: "#",
      // icon: IconHelp,
    },
  ],
  documents: [
    {
      name: "Saved Match Strategies (WIP)",
      url: "#",
      // icon: IconDatabase,
    },
  ],
}

export function AppSidebar({ ...props }: React.ComponentProps<typeof Sidebar>) {
  const { setOpenMobile } = useSidebar()
  const touchStartRef = React.useRef<{ x: number; y: number } | null>(null)

  const handleTouchStart = (e: React.TouchEvent) => {
    const touch = e.touches[0]
    if (!touch) return

    touchStartRef.current = { x: touch.clientX, y: touch.clientY }
  }

  const handleTouchEnd = (e: React.TouchEvent) => {
    if (!touchStartRef.current) return

    const touch = e.changedTouches[0]
    if (!touch) return

    const deltaX = touch.clientX - touchStartRef.current.x
    const deltaY = touch.clientY - touchStartRef.current.y
    const minSwipeDistance = 60

    if (Math.abs(deltaX) > Math.abs(deltaY) && Math.abs(deltaX) > minSwipeDistance) {
      if (deltaX < -minSwipeDistance) {
        e.preventDefault()
        haptics.light()
        setOpenMobile(false)
      }
    }

    touchStartRef.current = null
  }

  React.useEffect(() => {
    const handleGlobalTouchStart = (e: TouchEvent) => {
      const sidebar = document.querySelector('[data-sidebar="sidebar"]')
      if (sidebar && !sidebar.contains(e.target as Node)) {
        const touch = e.touches[0]
        if (!touch) return

        touchStartRef.current = { x: touch.clientX, y: touch.clientY }
      }
    }

    const handleGlobalTouchEnd = (e: TouchEvent) => {
      if (!touchStartRef.current) return

      const sidebar = document.querySelector('[data-sidebar="sidebar"]')
      if (sidebar && !sidebar.contains(e.target as Node)) {
        const touch = e.changedTouches[0]
        if (!touch) return

        const deltaX = touch.clientX - touchStartRef.current.x
        const deltaY = touch.clientY - touchStartRef.current.y
        const minSwipeDistance = 60

        if (Math.abs(deltaX) > Math.abs(deltaY) && Math.abs(deltaX) > minSwipeDistance) {
          if (deltaX < -minSwipeDistance) {
            e.preventDefault()
            haptics.light()
            setOpenMobile(false)
          }
        }
      }

      touchStartRef.current = null
    }

    document.addEventListener('touchstart', handleGlobalTouchStart, { passive: true })
    document.addEventListener('touchend', handleGlobalTouchEnd, { passive: false })

    return () => {
      document.removeEventListener('touchstart', handleGlobalTouchStart)
      document.removeEventListener('touchend', handleGlobalTouchEnd)
    }
  }, [setOpenMobile])

  return (
    <Sidebar variant="inset" {...props}>
      <SidebarHeader
        onTouchStart={handleTouchStart}
        onTouchEnd={handleTouchEnd}
      >
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton
              asChild
              className="data-[slot=sidebar-menu-button] h-fit"
            >
              <a href="/" title="Dashboard">
                <img
                  src={HunterEyesHorizontalLogo}
                  className="row-span-4 scale-75 dark:invert"
                  width="240"
                  height="56"
                  alt="Hunter Eyes"
                />
              </a>
            </SidebarMenuButton>
            <Separator className="my-1" />
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>
      <SidebarContent
        onTouchStart={handleTouchStart}
        onTouchEnd={handleTouchEnd}
      >
        <NavMain items={data.navMain} />
      </SidebarContent>
      <SidebarFooter>
        <div className="px-2 py-1">
          <DataAttribution sources={['tba', 'nexus']} variant="compact" />
        </div>
        <NavUser />
      </SidebarFooter>
    </Sidebar>
  )
}
