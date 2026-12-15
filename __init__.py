# -*- coding: utf-8 -*-
"""
Created on Thu Feb 12 18:33:59 2026

@author: frama
"""

def classFactory(iface):
    from .geo_section_digitizer import GeoSectionDigitizer
    return GeoSectionDigitizer(iface)