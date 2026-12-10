import React from 'react'
import { useTempleName } from '../../lib/templeName.js'

// The temple name with the small place line under it, in the language on screen.
// Used by screen headers and printed slips; each caller passes its own classes / styles.
//   <TempleHeading nameClass="font-serif text-xl font-bold" placeClass="text-sm text-gray-600" />
// Just the name, in the language on screen (footers like "<name> · Pooja Report").
export function TempleTitle() {
  return useTempleName().title
}

export default function TempleHeading({ nameClass = '', placeClass = '', nameStyle, placeStyle, upper = false, as: Tag = 'div' }) {
  const { title, place } = useTempleName()
  return (
    <>
      <Tag className={nameClass} style={nameStyle}>{upper ? title.toUpperCase() : title}</Tag>
      <div className={placeClass} style={placeStyle}>{place}</div>
    </>
  )
}
